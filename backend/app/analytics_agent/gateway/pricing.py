"""Versioned app-owned model pricing used for budgets/cost accounting."""

from __future__ import annotations

PRICE_TABLE_VERSION = "prices-2026-12-25"


def compute_cost(
    *,
    input_tokens: int,
    cached_input_tokens: int,
    output_tokens: int,
    input_price_per_m: float,
    cache_read_price_per_m: float,
    output_price_per_m: float,
) -> float:
    prompt = max(0, int(input_tokens))
    cached = max(0, min(int(cached_input_tokens), prompt))
    uncached = prompt - cached
    completion = max(0, int(output_tokens))
    cost = (
        uncached * float(input_price_per_m)
        + cached * float(cache_read_price_per_m)
        + completion * float(output_price_per_m)
    ) / 1_000_000
    return round(cost, 8)
