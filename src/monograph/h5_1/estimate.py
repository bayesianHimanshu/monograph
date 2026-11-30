"""What H5.1's runs will cost, before they run (docs/h5_1/PLAN.md, "Models and budget").

* **Prior** (before dev): C0 from each question's history counted with the token-counting endpoint, with H5's cache
  model (`h5/estimate.py`, which reproduced H5's second probe); C1, C3 and C3-oracle from the session's turns and
  the stated per-call assumptions below, with no cache hits assumed for them (an upper side).
* **Measured** (after dev): each configuration's dev cost per turn read (ingestion) and per question, scaled to the
  target split's turns and questions.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from monograph.extract.pricing import rate
from monograph.h5 import estimate as h5_estimate
from monograph.h5.run import Config
from monograph.h5_1 import cost
from monograph.memory.c1 import K, N
from monograph.sessions.generate import Session
from monograph.sessions.length import TokenCounter

CHARS_PER_TOKEN = 2.2  # H5's measured ratio for these sessions (the manifest's counts against their characters)
EXTRACT_SYSTEM_TOKENS = 4_000  # instructions, schema and the log's own context
EXTRACT_OUTPUT_TOKENS = 400  # the JSON and any thinking, per call
EXTRACT_REPAIR_SHARE = 0.10  # extra calls for repair rounds
SUMMARY_SYSTEM_TOKENS = 500
SUMMARY_TOKENS = 1_100  # 800 words
SUMMARY_OUTPUT_TOKENS = 1_600
LOG_QUESTION_CALLS = 5  # tool calls and the answer
LOG_QUESTION_INPUT_TOKENS = 10_000  # per call: prompt, tools, the last 10 turns, tool results
QUESTION_OUTPUT_TOKENS = 800
M = Decimal(1_000_000)


@dataclass(frozen=True, slots=True)
class Line:
    config: Config
    sessions: int
    questions: int
    ingestion: Decimal
    question_cost: Decimal
    basis: str  # prior | measured

    @property
    def total(self) -> Decimal:
        return self.ingestion + self.question_cost


def _tokens(text: str) -> int:
    return int(len(text) / CHARS_PER_TOKEN)


def _plain(model: str, prompt: int, output: int) -> Decimal:
    p = rate(model, prompt).price
    return (p.input * prompt + p.output * output) / M


def prior(
    config: Config,
    sessions: Mapping[str, Session],
    questions: Sequence[Mapping[str, Any]],
    counter: TokenCounter,
) -> Line:
    ingestion = question = Decimal(0)
    n_q = 0
    for sid, session in sessions.items():
        qs = sorted((q for q in questions if q["script"] == sid), key=lambda q: (q["at"], q["id"]))
        n_q += len(qs)
        last = max(datetime.fromisoformat(q["at"]) for q in qs)
        turns = [t for t in session.turns if t.at < last]
        if config.arm == "C0":
            tokens = h5_estimate.history_tokens(session, qs, counter)
            question += h5_estimate.costs(tokens, config.model)[0]
            continue
        if config.arm == "C3":
            calls = [_tokens(t.text) for t in turns]
            per = [_plain(config.model, EXTRACT_SYSTEM_TOKENS + c, EXTRACT_OUTPUT_TOKENS) for c in calls]
            ingestion += sum(per, Decimal(0)) * Decimal(str(1 + EXTRACT_REPAIR_SHARE))
        if config.arm == "C1":
            for start in range(0, max(0, len(turns) - K - N + 1), N):
                chunk = sum(_tokens(t.text) for t in turns[start : start + N])
                ingestion += _plain(config.model, SUMMARY_SYSTEM_TOKENS + SUMMARY_TOKENS + chunk, SUMMARY_OUTPUT_TOKENS)
            for q in qs:
                verbatim = [t for t in session.history(datetime.fromisoformat(q["at"]))][-(N + K) :]
                prompt = SUMMARY_TOKENS + sum(_tokens(t.text) for t in verbatim) + 1_500
                question += _plain(config.model, prompt, QUESTION_OUTPUT_TOKENS)
            continue
        for _ in qs:  # C3, C3-oracle
            per_call = _plain(config.model, LOG_QUESTION_INPUT_TOKENS, QUESTION_OUTPUT_TOKENS // LOG_QUESTION_CALLS)
            question += per_call * LOG_QUESTION_CALLS
    return Line(config, len(sessions), n_q, ingestion, question, "prior")


def measured(
    config: Config,
    dev: Mapping[str, cost.SessionCost],
    turns_read: Mapping[str, int],
    target_turns: int,
    target_questions: int,
    target_sessions: int,
) -> Line:
    """Scale dev's cost per turn read and per question to the target's turns and questions."""
    dev_turns = sum(turns_read[s] for s in dev)
    ingestion = sum((s.ingestion for s in dev.values()), Decimal(0))
    q_cost = sum((s.question_cost for s in dev.values()), Decimal(0))
    n_q = sum(s.questions for s in dev.values())
    per_turn = ingestion / dev_turns if dev_turns else Decimal(0)
    per_q = q_cost / n_q if n_q else Decimal(0)
    return Line(
        config, target_sessions, target_questions, per_turn * target_turns, per_q * target_questions, "measured"
    )
