"""C0: the full chat history in context, with prompt caching on the history prefix.

The first user message is a list of text blocks: the history before the question, split at the session's earlier
question times, then the question. The last history block carries a cache breakpoint, so the next question of the
session (whose history extends this one) reads this prefix from the cache: its earlier blocks are byte-identical,
and the previous breakpoint is one block back, inside the API's lookback. With the static prefix (tools and system)
and the API's automatic breakpoint on the last block, a request uses 3 of the 4 breakpoints.

The shared agent loop (`agent/loop.py`, pinned by earlier experiments, so not edited) sends its `question` argument
unchanged as the first message's content; C0 passes the block list there.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from monograph.agent.arms import Arm
from monograph.memory.answer import answer_only_arm, question_message
from monograph.sessions.generate import Session

INTRO = "The session so far, oldest first:"


def history_blocks(session: Session, at: datetime, cuts: Sequence[datetime]) -> list[dict[str, Any]]:
    """The history before `at`, one block per stretch between consecutive cut times (the session's question times,
    every one before `at`); the last block has the cache breakpoint."""
    turns = session.history(at)
    edges = sorted({c for c in cuts if c < at})
    blocks: list[list[str]] = [[]]
    k = 0
    for t in turns:
        while k < len(edges) and t.at >= edges[k]:
            blocks.append([])
            k += 1
        blocks[-1].append(t.text)
    texts = ["\n\n".join(b) for b in blocks if b]
    if not texts:
        return []
    texts[0] = INTRO + "\n\n" + texts[0]
    out: list[dict[str, Any]] = [{"type": "text", "text": t + "\n\n"} for t in texts]
    out[-1]["cache_control"] = {"type": "ephemeral"}
    return out


def first_message(session: Session, at: datetime, cuts: Sequence[datetime], question: str) -> list[dict[str, Any]]:
    return [*history_blocks(session, at, cuts), {"type": "text", "text": question}]


class FullHistory:
    """C0's memory of one session: nothing to prepare; each question gets the whole history before it."""

    def __init__(self, session: Session, questions: Sequence[dict[str, Any]] | Sequence[Any]) -> None:
        self._session = session
        self._cuts = sorted({datetime.fromisoformat(q["at"]) for q in questions})

    def prepare(self) -> list[dict[str, Any]]:
        return []

    def for_question(self, question: Any) -> tuple[Arm, Any]:
        at = datetime.fromisoformat(question["at"])
        return answer_only_arm("C0"), first_message(self._session, at, self._cuts, question_message(question))

    def annotate(self, record: dict[str, Any], question: Any) -> None:
        return None
