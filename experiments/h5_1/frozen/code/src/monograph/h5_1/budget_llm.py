"""The spend guard for structured-output calls (C3's extraction, C1's summaries), as `agent/budget.py`'s
`BudgetedClient` is for the agent loop's calls: wrapped inside the response cache, so it sees only real API calls;
each call reserves its worst case (every input character as one token at the dearest input rate, plus the full
output budget), then is charged its actual cost against the same guard."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from monograph.agent.budget import SpendGuard
from monograph.extract.llm import LlmClient, LlmRequest, LlmResponse
from monograph.extract.pricing import dearest


def worst_case_cost(request: LlmRequest) -> Decimal:
    p = dearest(request.model)
    chars = len(request.system) + sum(len(m.text) for m in request.messages) + len(str(request.schema))
    input_rate = max(p.input, p.cache_write, p.cache_read)
    return (input_rate * chars + p.output * request.settings.max_tokens) / Decimal(1_000_000)


class BudgetedLlmClient:
    def __init__(self, inner: LlmClient, guard: SpendGuard) -> None:
        self._inner = inner
        self._guard = guard

    def complete(self, request: LlmRequest) -> LlmResponse:
        worst = worst_case_cost(request)
        self._guard.reserve(worst)
        actual = Decimal(0)
        info: dict[str, Any] = {"model": request.model, "tag": "structured", "request_id": None}
        try:
            response = self._inner.complete(request)
            billed = response.usage.rate(request.model)
            actual = response.usage.cost_usd(request.model)
            info |= {"request_id": response.request_id, "prompt_tokens": response.usage.prompt_tokens}
            info["rate"] = billed.tier
            if not billed.confirmed:
                info["rate_unconfirmed"] = True
            return response
        finally:
            self._guard.settle(worst, actual, info)
