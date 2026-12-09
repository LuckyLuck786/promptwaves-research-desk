"""What a run of model calls would cost at the providers' list prices."""

from __future__ import annotations

from desk.config import MODEL_PRICES_USD_PER_MILLION, TOKENS_PER_MILLION, USD_TO_INR
from desk.research.llm import Usage


def call_cost_usd(usage: Usage) -> float | None:
    """List price of one call in US dollars, or None when the model has no published price here."""
    price = MODEL_PRICES_USD_PER_MILLION.get(usage.model)
    if price is None:
        return None
    per_input, per_output = price
    return (usage.input_tokens * per_input + usage.output_tokens * per_output) / TOKENS_PER_MILLION


def run_cost(usages: list[Usage]) -> dict[str, float | int]:
    """Total list price of the priced calls in dollars and rupees, and how many calls had no price."""
    costs = [call_cost_usd(u) for u in usages]
    usd = sum(c for c in costs if c is not None)
    return {"cost_usd": round(usd, 5), "cost_inr": round(usd * USD_TO_INR, 3), "unpriced_calls": costs.count(None)}
