"""C1: a rolling summary (docs/h5_1/PLAN.md, "Arms").

When the unsummarized turns reach N + K, the oldest N are folded into the summary by the same model (the previous
summary and those N turns in, a new summary of at most 800 words out). N = 20, K = 10: a question sees the summary
and the last 10 to 29 turns verbatim. The summaries are built once per session (in `prepare`, over every turn
before the session's last question) and shared by its questions; each fold's calls are charged to the session.

The summarizer is asked for at most 800 words; a longer summary gets up to 3 rounds of length feedback (as H4's
repair loops do) and is then cut to its first 800 words, recorded as truncated.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime
from decimal import Decimal
from importlib import resources
from typing import Any

from monograph.agent.arms import Arm
from monograph.extract.config import MAX_REPAIR_ROUNDS, Settings
from monograph.extract.llm import LlmClient, LlmRequest, LlmResponse, Message, Usage
from monograph.memory.answer import answer_only_arm, question_message
from monograph.sessions.generate import Session, Turn

N, K = 20, 10
MAX_WORDS = 800
PROMPT_VERSION = "v1"
SUMMARY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"summary": {"type": "string", "description": f"The new summary, at most {MAX_WORDS} words."}},
    "required": ["summary"],
    "additionalProperties": False,
}


def summarize_system(version: str = PROMPT_VERSION) -> str:
    text = (resources.files("monograph.memory") / "prompts" / f"summarize_{version}.md").read_text(encoding="utf-8")
    return text + "\n" + json.dumps(SUMMARY_SCHEMA, indent=1, sort_keys=True) + "\n"


@dataclass(frozen=True, slots=True)
class Fold:
    at: datetime  # when the turn that triggered it arrived
    folded: int  # turns summarized so far (a prefix of the session's turns)
    summary: str


def fold_message(summary: str, turns: Sequence[Turn]) -> str:
    old = summary or "(empty: this is the start of the session)"
    body = "\n\n".join(t.text for t in turns)
    return f"The summary so far:\n\n{old}\n\nThe next turns:\n\n{body}"


class RollingSummary:
    """C1's memory of one session."""

    def __init__(
        self, session: Session, questions: Sequence[Any], client: LlmClient, model: str, settings: Settings
    ) -> None:
        self._session = session
        self._last = max(datetime.fromisoformat(q["at"]) for q in questions)
        self._client = client
        self._model = model
        self._settings = settings
        self._system = summarize_system()
        self.folds: list[Fold] = []

    def prepare(self) -> list[dict[str, Any]]:
        steps = []
        turns = [t for t in self._session.turns if t.at < self._last]
        summary, folded = "", 0
        for i, t in enumerate(turns):
            if i + 1 - folded < N + K:
                continue
            chunk = turns[folded : folded + N]
            messages = [Message("user", fold_message(summary, chunk))]
            calls, ok, truncated, summary = self._fold(messages, summary)
            usage = Usage()
            for r in calls:
                u = r.usage
                usage = Usage(
                    usage.input_tokens + u.input_tokens,
                    usage.output_tokens + u.output_tokens,
                    usage.cache_read_tokens + u.cache_read_tokens,
                    usage.cache_write_tokens + u.cache_write_tokens,
                )
            folded += N
            self.folds.append(Fold(t.at, folded, summary))
            steps.append(
                {
                    "step": "fold",
                    "turn": t.number,
                    "folded_turns": folded,
                    "ok": ok,
                    "truncated": truncated,
                    "calls": len(calls),
                    "summary_words": len(summary.split()),
                    "usage": asdict(usage),
                    "cost_usd": str(sum((r.usage.cost_usd(self._model) for r in calls), Decimal(0))),
                    "latency_s": round(sum(r.latency_s for r in calls), 3),
                    "from_cache": all(r.from_cache for r in calls),
                    "request_ids": [r.request_id for r in calls],
                    "stop_reasons": [r.stop_reason for r in calls],
                }
            )
        return steps

    def _fold(self, messages: list[Message], old: str) -> tuple[list[LlmResponse], bool, bool, str]:
        """One fold: the summary, then up to MAX_REPAIR_ROUNDS rounds of length feedback; a summary still over the
        limit is cut to its first MAX_WORDS words. An unreadable answer keeps the old summary (the folded turns are
        then lost from memory). Returns (calls, readable, truncated, summary)."""
        calls: list[LlmResponse] = []
        summary: str | None = None
        for round_ in range(MAX_REPAIR_ROUNDS + 1):
            request = LlmRequest(self._model, self._system, SUMMARY_SCHEMA, tuple(messages), self._settings)
            response = self._client.complete(request)
            calls.append(response)
            try:
                summary = str(json.loads(response.text or "")["summary"])
            except (json.JSONDecodeError, KeyError, TypeError):
                summary = None
            words = len(summary.split()) if summary is not None else 0
            if summary is not None and words <= MAX_WORDS:
                return calls, True, False, summary
            if round_ == MAX_REPAIR_ROUNDS or response.text is None or response.truncated or response.refused:
                break
            problem = f"has {words} words" if summary is not None else "is not valid JSON with a summary"
            messages += [
                Message("assistant", response.text),
                Message(
                    "user",
                    f"Your summary {problem}; the limit is {MAX_WORDS} words. Write it again, at most {MAX_WORDS}"
                    " words, keeping the facts the assistant may need later.",
                ),
            ]
        if summary is None:
            return calls, False, False, old
        return calls, True, True, " ".join(summary.split()[:MAX_WORDS])

    def state(self, at: datetime) -> tuple[str, list[Turn]]:
        """The summary and the verbatim turns a question at `at` sees."""
        fold = next((f for f in reversed(self.folds) if f.at < at), None)
        history = self._session.history(at)
        folded = fold.folded if fold else 0
        return (fold.summary if fold else ""), history[folded:]

    def for_question(self, question: Any) -> tuple[Arm, Any]:
        at = datetime.fromisoformat(question["at"])
        summary, recent = self.state(at)
        parts = [f"Summary of the earlier turns:\n\n{summary or '(none yet)'}", "The most recent turns, oldest first:"]
        parts += [t.text for t in recent]
        parts.append(question_message(question))
        return answer_only_arm("C1"), "\n\n".join(parts)

    def annotate(self, record: dict[str, Any], question: Any) -> None:
        summary, recent = self.state(datetime.fromisoformat(question["at"]))
        record["c1"] = {"summary_words": len(summary.split()), "verbatim_turns": len(recent)}
