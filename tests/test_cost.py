import pytest

from desk.config import MODEL_PRICES_USD_PER_MILLION, USD_TO_INR
from desk.research.cost import call_cost_usd, run_cost
from desk.research.llm import Usage


def test_priced_call_uses_the_input_and_output_rates():
    per_input, per_output = MODEL_PRICES_USD_PER_MILLION["openai/gpt-5"]
    usage = Usage("judge", "gateway", "openai/gpt-5", 1_000_000, 100_000, 1.0)
    assert call_cost_usd(usage) == pytest.approx(per_input + per_output / 10)


def test_models_without_a_price_are_counted_not_guessed():
    priced = Usage("bull", "groq", "openai/gpt-oss-120b", 2000, 500, 1.0)
    unknown = Usage("bear", "gemini", "gemini-3.5-flash", 2000, 500, 1.0)
    totals = run_cost([priced, unknown])
    assert totals["unpriced_calls"] == 1
    assert totals["cost_usd"] == pytest.approx(call_cost_usd(priced), abs=1e-5)
    assert totals["cost_inr"] == pytest.approx(totals["cost_usd"] * USD_TO_INR, abs=1e-3)


def test_no_calls_cost_nothing():
    assert run_cost([]) == {"cost_usd": 0, "cost_inr": 0, "unpriced_calls": 0}
