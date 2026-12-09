import asyncio
from datetime import date

import pandas as pd
import pytest

from desk.config import MAX_DRAWDOWN_LIMIT, MAX_POSITION_WEIGHT, MAX_SECTOR_WEIGHT, MIN_CASH_WEIGHT, PROBABILITY_CEILING
from desk.evidence.builders import profile_document, results_document
from desk.evidence.models import Document, Trust
from desk.market.stats import COIN_FLIP_BRIER, backtest, base_rate
from desk.market.universe import WATCHLIST, get_stock
from desk.portfolio.risk import build_portfolio, max_drawdown
from desk.research.citations import Claim, verify
from desk.research.forecast import Factor, combine
from desk.research.pipeline import Desk
from tests.conftest import DOC as DOC_TAG
from tests.conftest import FakeLLM

DOC = Document(
    id="PX-TEST",
    ticker="TEST.NS",
    title="t",
    kind="price_stats",
    source_name="data",
    url=None,
    published_at=None,
    trust=Trust.DATA,
    text="Test Co last close Rs 1,234.50 on 2026-12-09. 20-day return +3.10% versus NIFTY 50 +1.20%.",
)


def claim(text: str, quote: str, doc_id: str = "PX-TEST") -> Claim:
    return verify(
        Claim(id="C1", agent="bull", claim=text, doc_id=doc_id, quote=quote, strength=2, stance="bull"), {DOC.id: DOC}
    )


# ---- citations -------------------------------------------------------------------
def test_exact_quote_with_matching_numbers_is_verified():
    assert claim(
        "It returned 3.10% in 20 days, beating the NIFTY 50.", "20-day return +3.10% versus NIFTY 50 +1.20%"
    ).verified


def test_comma_and_currency_formatting_do_not_break_matching():
    assert claim("The stock closed at 1234.50.", "last close Rs 1,234.50 on 2026-12-09").verified


def test_invented_quote_is_discarded():
    c = claim("Profit fell sharply.", "net profit fell 42% in the quarter")
    assert not c.verified
    assert "not found" in c.reason


def test_number_not_in_quote_is_discarded():
    c = claim("It returned 9.5% in 20 days.", "20-day return +3.10% versus NIFTY 50 +1.20%")
    assert not c.verified
    assert "9.5" in c.reason


def test_unknown_document_is_discarded():
    assert not claim("Anything.", "last close Rs 1,234.50", doc_id="NW-FAKE-1").verified


# ---- forecast ---------------------------------------------------------------------
def test_no_evidence_returns_the_base_rate():
    assert combine(0.55, []) == 0.55


def test_evidence_moves_probability_in_its_direction():
    up = combine(0.5, [Factor("C1", +1, 3, Trust.DATA, "")])
    down = combine(0.5, [Factor("C1", -1, 3, Trust.DATA, "")])
    assert down < 0.5 < up


def test_media_evidence_counts_less_than_data():
    data = combine(0.5, [Factor("C1", +1, 3, Trust.DATA, "")])
    media = combine(0.5, [Factor("C1", +1, 3, Trust.MEDIA, "")])
    assert 0.5 < media < data


def test_total_shift_is_capped_and_never_certain():
    many = [Factor(f"C{i}", +1, 3, Trust.OFFICIAL, "") for i in range(50)]
    assert combine(0.8, many) <= PROBABILITY_CEILING


def test_base_rate_counts_non_overlapping_windows():
    idx = pd.bdate_range("2025-01-01", periods=101)
    index = pd.Series(range(100, 201), index=idx, dtype=float)
    stock = index * pd.Series([1.0 + 0.001 * i for i in range(101)], index=idx)
    br = base_rate(stock, index, horizon=20)
    assert br.windows == 5
    assert br.wins == 5
    assert 0.5 < br.shrunk < br.raw


def test_backtest_forecasts_each_window_only_from_earlier_ones():
    # After 8 straight wins the shrunk forecast is (8 + 10) / (8 + 20); the 9th window is a loss.
    result = backtest([True] * 8 + [False], min_history=8)
    assert result.forecasts == 1
    assert result.brier == pytest.approx((18 / 28) ** 2)
    assert result.brier > COIN_FLIP_BRIER
    assert not result.beats_coin_flip


def test_backtest_beats_a_coin_flip_on_a_steady_winner():
    result = backtest([True] * 30, min_history=8)
    assert result.forecasts == 22
    assert result.beats_coin_flip


def test_backtest_without_enough_history_scores_nothing():
    result = backtest([True] * 5)
    assert result.forecasts == 0
    assert not result.beats_coin_flip


# ---- portfolio --------------------------------------------------------------------
def test_portfolio_respects_every_limit(market):
    probs = {s.ticker: 0.7 for s in WATCHLIST}
    p = build_portfolio(probs, set(), market.closes())
    assert all(limit["ok"] for limit in p["limits"])
    assert max(h["weight"] for h in p["holdings"]) <= MAX_POSITION_WEIGHT + 1e-9
    assert max(p["sector_weights"].values()) <= MAX_SECTOR_WEIGHT + 1e-9
    assert p["cash_inr"] >= p["capital_inr"] * MIN_CASH_WEIGHT * 0.99
    assert len(p["stress_tests"]) >= 4


def test_no_edge_means_all_cash(market):
    p = build_portfolio({s.ticker: 0.5 for s in WATCHLIST}, set(), market.closes())
    assert p["holdings"] == []
    assert p["cash_inr"] == p["capital_inr"]


def test_drawdown_is_scaled_inside_the_limit(market):
    closes = market.closes().copy()
    crash = closes.index[-100]
    closes.loc[crash:, "HDFCBANK.NS"] *= 0.1
    p = build_portfolio({"HDFCBANK.NS": 0.8}, set(), closes)
    assert p["scaled_for_drawdown"]
    assert next(x for x in p["limits"] if x["limit"].startswith("Max drawdown"))["actual"] <= MAX_DRAWDOWN_LIMIT + 1e-6


def test_max_drawdown():
    assert abs(max_drawdown(pd.Series([0.1, -0.5, 0.2])) - 0.5) < 1e-9


def test_typographic_hyphens_are_normalised():
    nb = "\u2011"  # non-breaking hyphen, as models often write it
    assert claim(f"Its 20{nb}day return was +3.10%.", f"20{nb}day return +3.10% versus NIFTY 50 +1.20%").verified


def test_old_quarterly_results_are_labelled_stale_and_profile_is_dated():
    stock = get_stock("HDFCBANK.NS")
    income = pd.DataFrame({pd.Timestamp("2025-06-30"): [1.0e11]}, index=["Net Income"])
    old = results_document(stock, income, today=date(2026, 12, 9))
    assert "about 17 months old" in old.text
    assert old.flags
    fresh = results_document(stock, income, today=date(2025, 8, 15))
    assert "months old" not in fresh.text
    assert not fresh.flags
    profile = profile_document(stock, {"trailingPE": 18.9}, today=date(2026, 12, 9))
    assert profile.published_at == "2026-12-09"
    assert "fetched on 2026-12-09" in profile.text


def test_near_verbatim_quote_keeps_the_real_passage_for_highlighting():
    c = claim("It returned 3.10% in 20 days.", "Test Co last close Rs 1,234.50 on 2026-12-09. 20-day return +3.10% vs")
    assert c.verified
    assert c.match.startswith("test co last close")
    assert c.match in "test co last close rs 1234.50 on 2026-12-09. 20-day return +3.10% versus nifty 50 +1.20"


def test_stitched_quote_passes_only_when_every_piece_is_verbatim():
    assert claim(
        "It closed at 1234.50 and returned 3.10%.", "last close Rs 1,234.50 ... 20-day return +3.10% versus NIFTY 50"
    ).verified
    assert claim(
        "It returned 3.10% after closing at 1234.50.",
        "20-day return +3.10% versus NIFTY 50 +1.20%. Test Co last close Rs 1,234.50 on 2026-12-09",
    ).verified
    assert not claim("It returned 3.10%.", "20-day return +3.10% ... profit jumped 40% this quarter").verified
    # a number living only in a piece too short to check cannot support the claim
    assert not claim(
        "Sales hit 99 crore and it returned 3.10%.", "Rs 99 ... 20-day return +3.10% versus NIFTY 50"
    ).verified


# ---- debate hygiene and "what changed" ----------------------------------------
class EchoingLLM(FakeLLM):
    """Rebuttals repeat the claim they target, and the judge leaves "what changed" empty."""

    async def json(self, role, prefer, system, user, lead_model=None):
        data, usage = await super().json(role, prefer, system, user, lead_model)
        if role.endswith("rebuttal"):
            opponent = "bear" if role.startswith("bull") else "bull"
            for r in data["rebuttals"]:
                r["claim"] = f"{opponent} view based on recent prices."
        if role == "judge":
            data["what_changed"] = ""
        return data, usage


def test_rebuttal_that_repeats_the_opposing_claim_is_discarded(market):
    report = asyncio.run(Desk(market, EchoingLLM()).analyze("HDFCBANK.NS"))
    assert report["rebuttals"]
    assert not any(r["verified"] for r in report["rebuttals"])
    assert all("repeats an opposing claim" in r["reason"] for r in report["rebuttals"])


def test_what_changed_is_filled_in_when_the_judge_leaves_it_empty(market):
    desk = Desk(market, EchoingLLM())
    asyncio.run(desk.analyze("HDFCBANK.NS"))
    asyncio.run(
        desk.add_feed_item("Bank deposits rise in November", "", "Reuters", "https://www.reuters.com/x", "HDFCBANK.NS")
    )
    second = asyncio.run(desk.analyze("HDFCBANK.NS"))
    assert second["what_changed"].startswith("New since the last run: FD-1 (accepted)")
    assert "The forecast moved from" in second["what_changed"]


class FeedCitingLLM(FakeLLM):
    """The bear cites the live feed item, but the judge only weighs C1."""

    async def json(self, role, prefer, system, user, lead_model=None):
        data, usage = await super().json(role, prefer, system, user, lead_model)
        feed = next((m["id"] for m in DOC_TAG.finditer(user) if m["id"].startswith("FD-")), None)
        if role == "bear" and feed:
            data["claims"] = [
                {
                    "claim": "The regulator raised rates.",
                    "doc_id": feed,
                    "quote": "RBI raises repo rate by 50 basis points",
                    "strength": 3,
                }
            ]
        if role == "judge":
            data["factors"] = data["factors"][:1]
        return data, usage


def test_a_cited_live_feed_item_always_counts_in_the_forecast(market):
    desk = Desk(market, FeedCitingLLM())
    asyncio.run(
        desk.add_feed_item("RBI raises repo rate by 50 basis points", "", "RBI", "https://rbi.org.in/x", "MARKET")
    )
    report = asyncio.run(desk.analyze("HDFCBANK.NS"))
    feed_claims = [c for c in report["claims"] if c["doc_id"] == "FD-1" and c["verified"]]
    assert feed_claims
    factor = next(f for f in report["forecast"]["factors"] if f["claim_id"] == feed_claims[0]["id"])
    assert factor["direction"] == -1
    assert factor["weight"] == 3
    assert any("Judge skipped live feed item FD-1" in w for w in report["warnings"])
