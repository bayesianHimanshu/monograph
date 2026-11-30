"""C3 and C3-oracle: the bi-temporal log, its tools, and the last 10 turns verbatim (docs/h5_1/PLAN.md, "Arms").

C3's `prepare` reads every turn before the session's last question, in order, through the extractor (one record per
turn, with its calls and cost: the ingestion charged to the session). C3-oracle's `prepare` writes the gold stream's
events through the same write path and costs nothing. Both answer through the same tools and see the same turns.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from monograph.agent.arms import Arm
from monograph.memory.answer import question_message, tools_arm
from monograph.sessions.generate import Session
from monograph.temporal.events import Script
from monograph.temporal.extract import Extractor
from monograph.temporal.ingest import populate_oracle
from monograph.temporal.log import Rows, TemporalLog
from monograph.temporal.tools import DEFINITIONS, LogTools

RECENT_TURNS = 10


def recent_message(session: Session, question: Any) -> str:
    at = datetime.fromisoformat(question["at"])
    recent = session.history(at)[-RECENT_TURNS:]
    parts = [f"The last {len(recent)} turns of the session, oldest first:", *(t.text for t in recent)]
    return "\n\n".join([*parts, question_message(question)])


class LogMemory:
    """One session's log: populated by extraction (C3) or from the gold stream (C3-oracle)."""

    def __init__(
        self,
        arm: str,
        script: Script,
        session: Session,
        questions: Sequence[Any],
        log: TemporalLog,
        extractor: Extractor | None,
        read: Callable[[], Rows] | None = None,
    ) -> None:
        if (arm == "C3") != (extractor is not None):
            raise ValueError("C3 extracts; C3-oracle is populated from the stream")
        self.arm = arm
        self._script = script
        self._session = session
        self._last = max(datetime.fromisoformat(q["at"]) for q in questions)
        self.log = log
        self._extractor = extractor
        self._read = read or (lambda: self.log.store.rows(self.log.log))

    def prepare(self) -> list[dict[str, Any]]:
        if self._extractor is None:
            n = populate_oracle(self.log, self._script, self._session)
            return [{"step": "oracle", "rows": n, "log": self.log.log, "cost_usd": "0"}]
        steps = []
        for t in self._session.turns:
            if t.at >= self._last:
                break
            result = self._extractor.extract(t, self.log)
            steps.append({"step": "extract", "log": self.log.log, **result.as_dict()})
        return steps

    def for_question(self, question: Any) -> tuple[Arm, Any]:
        tools = LogTools(self._read, datetime.fromisoformat(question["at"]))
        return tools_arm(self.arm, DEFINITIONS, tools.execute), recent_message(self._session, question)

    def annotate(self, record: dict[str, Any], question: Any) -> None:
        record["log"] = self.log.log
