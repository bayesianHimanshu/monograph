"""C1: a rolling summary (docs/h5_1/PLAN.md, "Arms").

When the unsummarized turns reach N + K, the oldest N are folded into the summary by the same model (the previous
summary and those N turns in, a new summary of at most 800 words out). N = 20, K = 10: a question sees the summary
and the last 10 to 29 turns verbatim. The summaries are built once per session (in `prepare`, over every turn
before the session's last question) and shared by its questions; each fold is one model call, charged to the
session.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from importlib import resources
from typing import Any

from monograph.agent.arms import Arm
from monograph.extract.config import Settings
from monograph.extract.llm import LlmClient, LlmRequest, Message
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
            request = LlmRequest(
                self._model,
                self._system,
                SUMMARY_SCHEMA,
                (Message("user", fold_message(summary, chunk)),),
                self._settings,
            )
            response = self._client.complete(request)
            ok = True
            try:
                summary = str(json.loads(response.text or "")["summary"])
            except (json.JSONDecodeError, KeyError, TypeError):
                ok = False  # an unreadable fold keeps the old summary; the folded turns are lost from memory
            folded += N
            self.folds.append(Fold(t.at, folded, summary))
            steps.append(
                {
                    "step": "fold",
                    "turn": t.number,
                    "folded_turns": folded,
                    "ok": ok,
                    "summary_words": len(summary.split()),
                    "usage": {
                        "input_tokens": response.usage.input_tokens,
                        "output_tokens": response.usage.output_tokens,
                        "cache_read_tokens": response.usage.cache_read_tokens,
                        "cache_write_tokens": response.usage.cache_write_tokens,
                    },
                    "cost_usd": str(response.usage.cost_usd(self._model)),
                    "latency_s": response.latency_s,
                    "from_cache": response.from_cache,
                    "request_id": response.request_id,
                    "stop_reason": response.stop_reason,
                }
            )
        return steps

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
