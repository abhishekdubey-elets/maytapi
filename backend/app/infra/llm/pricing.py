"""LLM cost estimation. Prices are USD per 1M tokens and are *estimates*.

Provider prices change; override or extend with OPENMAYTAPI_LLM_PRICING_JSON, e.g.
  OPENMAYTAPI_LLM_PRICING_JSON='{"gpt-5-mini": {"input": 0.25, "output": 2.0}}'
"""

from __future__ import annotations

import json
from functools import lru_cache

from app.core.config import settings

_DEFAULTS: dict[str, dict[str, float]] = {
    "gpt-5": {"input": 1.25, "output": 10.0},
    "gpt-5-mini": {"input": 0.25, "output": 2.0},
    "gpt-4.1": {"input": 2.0, "output": 8.0},
    "gpt-4.1-mini": {"input": 0.4, "output": 1.6},
    "gpt-4o-mini": {"input": 0.15, "output": 0.6},
    "claude-opus-5-5": {"input": 5.0, "output": 25.0},
    "claude-sonnet-5-5": {"input": 3.0, "output": 15.0},
    "claude-haiku-4-5": {"input": 1.0, "output": 5.0},
    "text-embedding-3-small": {"input": 0.02, "output": 0.0},
    "text-embedding-3-large": {"input": 0.13, "output": 0.0},
    "mock-model": {"input": 0.0, "output": 0.0},
}


@lru_cache
def pricing_table() -> dict[str, dict[str, float]]:
    table = dict(_DEFAULTS)
    if settings.llm_pricing_json:
        table.update(json.loads(settings.llm_pricing_json))
    return table


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    table = pricing_table()
    price = table.get(model)
    if price is None:
        # Dated snapshots such as "claude-haiku-4-5-20251001": the longest known prefix wins.
        matches = [k for k in table if model.startswith(k)]
        price = table[max(matches, key=len)] if matches else {"input": 0.0, "output": 0.0}
    return round((input_tokens * price["input"] + output_tokens * price["output"]) / 1_000_000, 6)
