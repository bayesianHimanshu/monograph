"""C3's extraction: one session turn into typed assertions, written to the log (docs/h5_1/PLAN.md, "C3 extraction").

H4's `Extractor` is pinned by H4's PREREG and written for labels, so this is a short composition of the same pieces:

1. the first extraction (structured output on the generated JSON Schema of `AssertionExtraction`);
2. the Pydantic loop: invalid output gets H4's Pydantic feedback, up to `MAX_REPAIR_ROUNDS` rounds;
3. deterministic repair: H4's, then canonical values (`temporal.events.canonical`);
4. the SHACL loop: the extraction validated with the generated shapes, plus context checks against the log as
   known at the turn (the attribute belongs to the entity type, the key is of that type, the value is in the
   vocabulary, the fact is not valid after the turn, a retraction names a valid assertion), up to
   `MAX_REPAIR_ROUNDS` rounds;
5. the assertions without issues are written to the log in order; the rest are dropped and counted.

The prompt carries what C3's own log already holds (never the gold stream): every entity with the names it was
given and its current values, and the statements recorded in the 7 days before the turn's date. It is part of the
cached system prompt and changes only when the log does or the day changes.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from importlib import resources
from typing import Any

from monograph.core.instances import Instantiator
from monograph.core.models import AssertionExtraction
from monograph.extract.config import MAX_REPAIR_ROUNDS, Settings
from monograph.extract.llm import LlmClient, LlmRequest, LlmResponse, Message, Usage
from monograph.extract.repair.deterministic import repair
from monograph.extract.repair.pydantic_feedback import pydantic_feedback
from monograph.sessions.generate import Turn
from monograph.temporal.events import ATTRIBUTES, canonical, entity_type_of
from monograph.temporal.ingest import header
from monograph.temporal.log import Fact, TemporalLog, Told
from monograph.temporal.query import View
from monograph.validate.pydantic_side import PydanticValidator
from monograph.validate.shacl_side import ShaclValidator
from monograph.validate.verdict import Violation

PROMPT_VERSION = "v1"
RECENT_DAYS = 7


def load_instructions(version: str = PROMPT_VERSION) -> str:
    return (resources.files("monograph.temporal") / "prompts" / f"extract_{version}.md").read_text(encoding="utf-8")


@dataclass(frozen=True, slots=True)
class Prompts:
    instructions: str  # the instructions and the schema: the fixed part of the system prompt
    schema: dict[str, Any]  # the transformed schema sent as output_config.format

    @staticmethod
    def build(extraction_schema: dict[str, Any], version: str = PROMPT_VERSION) -> Prompts:
        """`extraction_schema` is generated/monograph.h5_1.extraction.schema.json, passed through the SDK's
        `anthropic.transform_schema` as H4 does, never edited by hand."""
        import anthropic

        schema = anthropic.transform_schema(extraction_schema)
        return Prompts(load_instructions(version) + "\n" + json.dumps(schema, indent=1, sort_keys=True) + "\n", schema)


def store_context(log: TemporalLog, day: date) -> str:
    """What the log holds, as known at the start of `day`: entities with names and current values, then the last
    7 days' statements."""
    from datetime import datetime, time

    v = View(log.rows, datetime.combine(day, time.min))
    if not v.known():
        return "The store is empty."
    lines = ["Entities in the store, with their values today:"]
    for e in v.entities():
        rows = [a for a in v.known() if a.entity == e]
        names = sorted({a.name for a in rows if a.name})
        now = [c for at in v.attributes(e) if (c := v.current(e, at)) is not None]
        values = "; ".join(f"{c.attribute} {c.value} from {c.valid_from} (told by {c.source})" for c in now)
        named = f" ({', '.join(names)})" if names else ""
        lines.append(f"- {rows[0].entity_type} {e}{named}: {values or 'no current value'}")
    since = day - timedelta(days=RECENT_DAYS)
    recent = [a for a in v.known() if a.recorded_at.date() >= since]
    if recent:
        lines.append(f"Statements recorded since {since.isoformat()}, oldest first:")
        for a in recent:
            what = "took back" if a.kind == "retract" else "said"
            when = a.recorded_at.strftime("%a %Y-%m-%d %H:%M")
            lines.append(
                f"- {when}, {a.source} ({a.channel}) {what}: {a.entity_type} {a.entity} {a.attribute} {a.value}"
                f" from {a.valid_from}"
            )
    return "\n".join(lines)


@dataclass
class Call:
    phase: str  # first | pydantic | shacl
    request_key: str
    stop_reason: str
    usage: Usage
    cost_usd: Decimal
    latency_s: float
    from_cache: bool
    request_id: str | None


@dataclass
class TurnExtraction:
    turn: int
    kind: str  # update | filler (recorded for the update-only sensitivity; never shown to the extractor)
    calls: list[Call] = field(default_factory=list)
    assertions: list[dict[str, Any]] = field(default_factory=list)  # the final extraction
    written: list[int] = field(default_factory=list)  # log row IDs
    dropped: list[dict[str, Any]] = field(default_factory=list)  # assertions not written, and why
    pydantic_rounds: int = 0
    shacl_rounds: int = 0
    invalid: str | None = None  # why nothing could be read, if so

    @property
    def cost_usd(self) -> Decimal:
        return sum((c.cost_usd for c in self.calls), Decimal(0))

    def as_dict(self) -> dict[str, Any]:
        usage = Usage()
        for c in self.calls:
            u = c.usage
            usage = Usage(
                usage.input_tokens + u.input_tokens,
                usage.output_tokens + u.output_tokens,
                usage.cache_read_tokens + u.cache_read_tokens,
                usage.cache_write_tokens + u.cache_write_tokens,
            )
        return {
            "turn": self.turn,
            "turn_kind": self.kind,
            "calls": len(self.calls),
            "phases": [c.phase for c in self.calls],
            "request_ids": [c.request_id for c in self.calls],
            "from_cache": all(c.from_cache for c in self.calls),
            "usage": asdict(usage),
            "cost_usd": str(self.cost_usd),
            "latency_s": round(sum(c.latency_s for c in self.calls), 3),
            "assertions": self.assertions,
            "written": self.written,
            "dropped": self.dropped,
            "pydantic_rounds": self.pydantic_rounds,
            "shacl_rounds": self.shacl_rounds,
            "invalid": self.invalid,
        }


def parse(text: str | None) -> tuple[Any, str | None]:
    if text is None:
        return None, "no text in the response"
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return None, str(exc)


class Extractor:
    def __init__(
        self,
        client: LlmClient,
        model: str,
        settings: Settings,
        prompts: Prompts,
        instantiator: Instantiator,
        shacl: ShaclValidator,
        max_rounds: int = MAX_REPAIR_ROUNDS,
    ) -> None:
        self._client = client
        self._model = model
        self._settings = settings
        self._prompts = prompts
        self._instantiator = instantiator
        self._shacl = shacl
        self._max_rounds = max_rounds

    # -------------------------------------------------------------------------------------------- run

    def extract(self, turn: Turn, log: TemporalLog) -> TurnExtraction:
        out = TurnExtraction(turn.number, turn.kind)
        system = self._prompts.instructions + "\nWhat the store already holds:\n" + store_context(log, turn.at.date())
        messages = [Message("user", f"Turn:\n\n{turn.text}")]
        response = self._call(system, messages, out, "first")
        payload, error = parse(response.text)

        for _ in range(self._max_rounds):  # the Pydantic loop
            _, violations = self._validate(turn, payload) if error is None else (None, [])
            if error is None and not violations:
                break
            response, payload, error = self._again(
                system, messages, out, response, "pydantic", pydantic_feedback(violations, error)
            )
            out.pydantic_rounds += 1
            if response is None:
                break
        payload = self._deterministic(payload)

        for _ in range(self._max_rounds):  # the SHACL and context loop
            model, violations = self._validate(turn, payload) if error is None else (None, [])
            if model is None:
                feedback = pydantic_feedback(violations, error)
            else:
                issues = self._issues(model, turn, log)
                if not issues:
                    break
                feedback = issue_feedback(issues)
            response, payload, error = self._again(system, messages, out, response, "shacl", feedback)
            out.shacl_rounds += 1
            if response is None:
                break
            payload = self._deterministic(payload)

        model, violations = self._validate(turn, payload) if error is None else (None, [])
        if model is None:
            out.invalid = error or "; ".join(v.describe() for v in violations)[:1000]
            return out
        issues = self._issues(model, turn, log)
        bad = {i for i, _ in issues}
        h = header(turn)
        round_ = len(out.calls) - 1
        for i, a in enumerate(model.assertions):
            record = a.model_dump(mode="json")
            out.assertions.append(record)
            if i in bad:
                out.dropped.append({**record, "why": [m for j, m in issues if j == i]})
                continue
            fact = Fact(
                a.entity_type.value,
                a.entity,
                a.attribute.value,
                a.value,
                a.valid_from,
                a.kind.value,  # type: ignore[arg-type]
                a.entity_name or "",
            )
            before = len(log.dropped)
            rows = log.write([fact], Told(turn.number, turn.at, a.told_by, h.channel, round_))
            out.written += [r.id for r in rows]
            if len(log.dropped) > before:
                out.dropped.append({**record, "why": [log.dropped[-1][2]]})
        return out

    # ------------------------------------------------------------------------------------------ steps

    def _call(self, system: str, messages: Sequence[Message], out: TurnExtraction, phase: str) -> LlmResponse:
        request = LlmRequest(self._model, system, self._prompts.schema, tuple(messages), self._settings)
        response = self._client.complete(request)
        out.calls.append(
            Call(
                phase,
                request.key(),
                response.stop_reason,
                response.usage,
                response.usage.cost_usd(self._model),
                response.latency_s,
                response.from_cache,
                response.request_id,
            )
        )
        return response

    def _again(
        self,
        system: str,
        messages: list[Message],
        out: TurnExtraction,
        last: LlmResponse,
        phase: str,
        feedback: str,
    ) -> tuple[Any, Any, str | None]:
        """Answer the feedback; (None, None, reason) if there is nothing to continue from."""
        if last.text is None or last.refused or last.truncated:
            return None, None, f"cannot continue: {last.stop_reason}"
        messages += [Message("assistant", last.text), Message("user", feedback)]
        response = self._call(system, messages, out, phase)
        payload, error = parse(response.text)
        return response, payload, error

    def _validate(self, turn: Turn, payload: Any) -> tuple[AssertionExtraction | None, list[Violation]]:
        if not isinstance(payload, dict):
            return None, [Violation("<record>", "type", "the answer must be a JSON object")]
        record = {"turn": turn.number, **payload}
        pydantic = PydanticValidator(turn.at.date())
        instance = self._instantiator.instantiate(AssertionExtraction, record)
        verdict = pydantic.check(instance)
        if not verdict.valid:
            return None, list(verdict.violations)
        return AssertionExtraction.model_validate(instance, context=pydantic.context), []

    @staticmethod
    def _deterministic(payload: Any) -> Any:
        """H4's deterministic repair, then canonical values where the attribute's vocabulary recognizes them."""
        if payload is None:
            return None
        repaired, _ = repair(copy.deepcopy(payload))
        if isinstance(repaired, dict):
            for a in repaired.get("assertions") or []:
                if isinstance(a, dict):
                    c = canonical(str(a.get("entity_type")), str(a.get("attribute")), a.get("value"))
                    if c is not None and a.get("attribute") != "name":
                        a["value"] = c
        return repaired

    def _issues(self, model: AssertionExtraction, turn: Turn, log: TemporalLog) -> list[tuple[int, str]]:
        """(assertion index, problem): the generated shapes, then context checks against the log."""
        out: list[tuple[int, str]] = []
        verdict = self._shacl.check(model)
        for v in verdict.violations:
            out.append((-1, f"{v.path}: {v.message}"))
        v_now = View(log.rows, turn.at)
        for i, a in enumerate(model.assertions):
            etype, attr = a.entity_type.value, a.attribute.value
            if attr not in ATTRIBUTES[etype]:
                out.append((i, f"a {etype} has no attribute {attr}; it has {sorted(ATTRIBUTES[etype])}"))
                continue
            if entity_type_of(a.entity) != etype:
                out.append((i, f"{a.entity} is not the key of a {etype}"))
            if canonical(etype, attr, a.value) is None:
                vocab = ATTRIBUTES[etype][attr]
                out.append((i, f"{a.value!r} is not a value of {etype}.{attr} ({vocab})"))
            if a.valid_from > turn.at.date():
                out.append((i, f"valid_from {a.valid_from} is after the turn's date {turn.at.date()}"))
            if a.kind.value == "retract":
                value = canonical(etype, attr, a.value)
                valid = v_now.valid(a.entity, attr)
                if not any(r.canonical == value and r.valid_from == a.valid_from for r in valid):
                    told = ", ".join(f"{r.value} from {r.valid_from}" for r in valid) or "none"
                    out.append((i, f"the retraction names no statement in the store; {a.entity} {attr} has: {told}"))
        return out


def issue_feedback(issues: Sequence[tuple[int, str]]) -> str:
    lines = ["Your previous answer has problems. Fix exactly these and answer again in full."]
    for i, message in issues:
        where = f"assertions[{i}]" if i >= 0 else "the extraction"
        lines.append(f"- at `{where}`: {message}")
    return "\n".join(lines)
