"""Length control in real tokens (docs/h5/PLAN.md, "Redesign (v2)").

Every length is measured with the token-counting endpoint (`messages.count_tokens`, Haiku 5.5's tokenizer), never
estimated from characters. A session's filler budget is calibrated: render, count the history at the last
question, rescale the budget by target / count, and repeat until the count is within `TOLERANCE` of the target.
Counts are cached by the sha256 of the counted text (data/h5/token_counts/), so a recalibration costs nothing.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

TARGET_TOKENS: dict[str, int] = {"L1": 150_000, "L2": 800_000, "probe": 150_000}
LENGTHS: tuple[str, ...] = ("L1", "L2")
TOLERANCE = 0.03
MAX_ROUNDS = 6
COUNT_MODEL = "claude-haiku-5-5"
FIRST_CHARS_PER_TOKEN = 2.2  # the starting guess only (the first probe measured about 2.2); counts decide


class TokenCounter(Protocol):
    def count(self, text: str) -> int: ...


class AnthropicCounter:
    """`sdk.messages.count_tokens` on one user message holding the text, minus the count of an empty-ish message
    (the message framing), cached by the text's sha256."""

    def __init__(self, sdk: Any, cache: Path, model: str = COUNT_MODEL) -> None:
        self._sdk = sdk
        self._cache = cache
        self._model = model
        self.calls = 0
        self._frame: int | None = None

    def _raw(self, text: str) -> int:
        key = hashlib.sha256(f"{self._model}\n{text}".encode()).hexdigest()
        path = self._cache / key[:2] / f"{key}.json"
        if path.exists():
            return int(json.loads(path.read_text(encoding="utf-8"))["input_tokens"])
        self.calls += 1
        result = self._sdk.messages.count_tokens(model=self._model, messages=[{"role": "user", "content": text}])
        n = int(result.input_tokens)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"model": self._model, "input_tokens": n}), encoding="utf-8")
        return n

    def count(self, text: str) -> int:
        if self._frame is None:
            self._frame = self._raw(".") - 1
        return self._raw(text) - self._frame


@dataclass(frozen=True, slots=True)
class Calibration:
    filler_chars: int
    tokens: int
    target: int
    rounds: int

    @property
    def off(self) -> float:
        return abs(self.tokens - self.target) / self.target


def calibrate(render: Callable[[int], str], target: int, counter: TokenCounter, update_chars: int = 0) -> Calibration:
    """`render(filler_chars)` returns the history text at the last question. Rescale until within tolerance."""
    budget = max(0, int(target * FIRST_CHARS_PER_TOKEN) - update_chars)
    tokens = counter.count(render(budget))
    rounds = 1
    while abs(tokens - target) / target > TOLERANCE and rounds < MAX_ROUNDS:
        text_chars = len(render(budget))
        per_token = text_chars / tokens
        budget = max(0, budget + int((target - tokens) * per_token))
        tokens = counter.count(render(budget))
        rounds += 1
    return Calibration(budget, tokens, target, rounds)
