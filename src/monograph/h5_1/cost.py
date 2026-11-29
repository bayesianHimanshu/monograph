"""H5.1's cost accounting (docs/h5_1/PLAN.md, "Cost accounting"), from the results JSONL alone.

Every call is priced on its own usage at the real rates (`extract/pricing.py`); a call served from the response
cache is counted at what it cost when it was made, so a session's cost does not depend on what else ran.

* a session's **ingestion** is its arm's `h5_1.prepare` lines (C3's extraction of every turn, C1's folds);
* **C3 update-only** is the same ingestion counted over update turns only (a sensitivity outside the verdict);
* the **cost per correct answer** is (ingestion + question cost) / correct answers, summed over sessions;
* the **break-even** for one session is n* = ingestion / (c0 - c3), with c0 and c3 the arms' mean cost per
  question there: the number of questions per session past which C3's total is below C0's (None when C3's
  questions cost as much as C0's);
* **C0 with no cache hits** reprices C0's cache reads and writes as plain input (another sensitivity: questions
  hours apart would miss the 5-minute cache).
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from monograph.extract.pricing import rate

METRIC = "h5_1"
Key = tuple[str, str, str, str]  # model, arm, length, split


def latest_runs(records: Iterable[Mapping[str, Any]], split: str) -> list[Mapping[str, Any]]:
    """The run and prepare lines of the latest run of each configuration on a split (a rerun replaces, in the
    report, the run before it; nothing is deleted)."""
    rows = [r for r in records if r.get("metric") in (f"{METRIC}.run", f"{METRIC}.prepare")]
    rows = [r for r in rows if r["details"].get("split") == split]
    last: dict[Key, str] = {}
    for r in rows:
        if r.get("metric") == f"{METRIC}.run":
            last[key(r["details"])] = str(r.get("run_id"))
    return [r for r in rows if last.get(key(r["details"])) == str(r.get("run_id"))]


def key(d: Mapping[str, Any]) -> Key:
    return (str(d["model"]), str(d["arm"]), str(d["length"]), str(d["split"]))


@dataclass
class SessionCost:
    script: str
    ingestion: Decimal = Decimal(0)
    ingestion_update_only: Decimal = Decimal(0)
    ingestion_calls: int = 0
    ingestion_latency: list[float] = field(default_factory=list)
    questions: int = 0
    correct: int = 0
    question_cost: Decimal = Decimal(0)
    question_cost_no_cache: Decimal = Decimal(0)
    tokens: dict[str, int] = field(
        default_factory=lambda: dict.fromkeys(
            ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"), 0
        )
    )

    @property
    def total(self) -> Decimal:
        return self.ingestion + self.question_cost

    @property
    def per_question(self) -> Decimal:
        return self.question_cost / self.questions if self.questions else Decimal(0)


def no_cache_cost(model: str, usage: Mapping[str, int]) -> Decimal:
    """The cost of a question's usage if no prompt token had been read from or written to the cache."""
    prompt = int(usage.get("input_tokens", 0)) + int(usage.get("cache_read_tokens", 0))
    prompt += int(usage.get("cache_write_tokens", 0))
    p = rate(model, prompt).price
    return (p.input * prompt + p.output * int(usage.get("output_tokens", 0))) / Decimal(1_000_000)


def sessions(records: Iterable[Mapping[str, Any]]) -> dict[Key, dict[str, SessionCost]]:
    """Per configuration, per script: what its session cost."""
    out: dict[Key, dict[str, SessionCost]] = defaultdict(dict)
    for r in records:
        d = r["details"]
        s = out[key(d)].setdefault(str(d["script"]), SessionCost(str(d["script"])))
        usage = d.get("usage") or {}
        for k in s.tokens:
            s.tokens[k] += int(usage.get(k, 0))
        cost = Decimal(str(d.get("cost_usd", "0")))
        if r["metric"] == f"{METRIC}.prepare":
            s.ingestion += cost
            s.ingestion_calls += int(d.get("calls", 1 if d.get("step") == "fold" else 0))
            if d.get("turn_kind") == "update":
                s.ingestion_update_only += cost
            if "latency_s" in d:
                s.ingestion_latency.append(float(d["latency_s"]))
        else:
            s.questions += 1
            s.correct += bool(d.get("correct"))
            s.question_cost += cost
            s.question_cost_no_cache += no_cache_cost(str(d["model"]), usage)
    return out


@dataclass(frozen=True, slots=True)
class ArmCost:
    sessions: int
    questions: int
    correct: int
    ingestion: Decimal
    ingestion_update_only: Decimal
    question_cost: Decimal
    question_cost_no_cache: Decimal
    tokens: dict[str, int]

    @property
    def total(self) -> Decimal:
        return self.ingestion + self.question_cost

    @property
    def per_question(self) -> Decimal:
        return self.question_cost / self.questions if self.questions else Decimal(0)

    @property
    def per_session(self) -> Decimal:
        return self.total / self.sessions if self.sessions else Decimal(0)

    @property
    def per_correct(self) -> Decimal | None:
        return self.total / self.correct if self.correct else None

    @property
    def per_correct_update_only(self) -> Decimal | None:
        return (self.ingestion_update_only + self.question_cost) / self.correct if self.correct else None

    @property
    def per_correct_no_cache(self) -> Decimal | None:
        return (self.ingestion + self.question_cost_no_cache) / self.correct if self.correct else None


def arm_cost(by_script: Mapping[str, SessionCost]) -> ArmCost:
    ss = list(by_script.values())
    tokens = dict.fromkeys(("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens"), 0)
    for s in ss:
        for k, v in s.tokens.items():
            tokens[k] += v
    return ArmCost(
        len(ss),
        sum(s.questions for s in ss),
        sum(s.correct for s in ss),
        sum((s.ingestion for s in ss), Decimal(0)),
        sum((s.ingestion_update_only for s in ss), Decimal(0)),
        sum((s.question_cost for s in ss), Decimal(0)),
        sum((s.question_cost_no_cache for s in ss), Decimal(0)),
        tokens,
    )


def break_even(c3: SessionCost, c0: SessionCost, update_only: bool = False) -> float | None:
    """Questions per session past which C3's total cost is below C0's, for one session."""
    ingestion = c3.ingestion_update_only if update_only else c3.ingestion
    gap = c0.per_question - c3.per_question
    if gap <= 0:
        return None
    return float(ingestion / gap)


@dataclass(frozen=True, slots=True)
class BreakEven:
    median: float | None
    low: float | None
    high: float | None
    sessions: int
    never: int  # sessions where C3's questions cost as much as C0's


def break_even_summary(
    c3: Mapping[str, SessionCost], c0: Mapping[str, SessionCost], update_only: bool = False
) -> BreakEven:
    common = sorted(set(c3) & set(c0))
    values = [break_even(c3[s], c0[s], update_only) for s in common]
    found = [v for v in values if v is not None]
    if not found:
        return BreakEven(None, None, None, len(common), len(common))
    return BreakEven(statistics.median(found), min(found), max(found), len(common), len(values) - len(found))


def percentile(values: Sequence[float], q: float) -> float | None:
    """The q-th percentile by the index method (H5's latency figures)."""
    if not values:
        return None
    v = sorted(values)
    return v[max(0, int(q * len(v)) - 1)] if q < 1 else v[-1]
