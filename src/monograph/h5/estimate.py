"""The cost of C0 on one session, before it runs (the exploratory L2 probe's estimate, docs/h5/DEVIATIONS.md).

Each question's history is measured with the token-counting endpoint. C0 puts a cache breakpoint on the last
history block, so question i reads from the cache the history the previous question wrote and writes the rest:

* expected: one call per question, cache read = H(i-1), cache write = H(i) - H(i-1), plus the question and the
  answer (OUTPUT_TOKENS, above the most any probe answer used);
* no cache hits: every question pays its whole history as uncached input (what it costs if caching fails).

Each request is priced at the rate its prompt size is billed at (Haiku's long-context rate above 100K tokens).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from monograph.extract.pricing import rate
from monograph.h5.run import HAIKU
from monograph.sessions.generate import Session, history_text
from monograph.sessions.length import TokenCounter

OUTPUT_TOKENS = 600  # the second probe's largest answer used 519
QUESTION_TOKENS = 200  # the system prompt, tool and question, above the second probe's uncached input
M = Decimal(1_000_000)


def history_tokens(session: Session, questions: Sequence[Mapping[str, Any]], counter: TokenCounter) -> list[int]:
    times = sorted({datetime.fromisoformat(str(q["at"])) for q in questions})
    by_time = {t: counter.count(history_text(session, t)) for t in times}
    return [by_time[datetime.fromisoformat(str(q["at"]))] for q in sorted(questions, key=lambda q: (q["at"], q["id"]))]


def costs(tokens: Sequence[int], model: str = HAIKU) -> tuple[Decimal, Decimal, int, int]:
    """(expected USD, USD with no cache hits, cache read tokens, cache write tokens)."""
    expected = none = Decimal(0)
    reads = writes = 0
    previous = 0
    for h in tokens:
        p = rate(model, h + QUESTION_TOKENS).price
        read, write = previous, max(0, h - previous)
        expected += (p.cache_read * read + p.cache_write * write + p.input * QUESTION_TOKENS) / M
        expected += p.output * OUTPUT_TOKENS / M
        none += (p.input * (h + QUESTION_TOKENS) + p.output * OUTPUT_TOKENS) / M
        reads, writes, previous = reads + read, writes + write, max(previous, h)
    return expected, none, reads, writes


def estimate(session: Session, questions: Sequence[Mapping[str, Any]], counter: TokenCounter) -> list[str]:
    tokens = history_tokens(session, questions, counter)
    expected, none, reads, writes = costs(tokens)
    return [
        f"{len(tokens)} questions; history {min(tokens)} to {max(tokens)} tokens (token-counting endpoint)",
        f"expected: USD {expected:.2f} ({reads} cache-read tokens, {writes} cache-write tokens)",
        f"with no cache hits at all: USD {none:.2f}",
    ]
