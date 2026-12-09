import pandas as pd

from desk.config import MAX_DRAWDOWN_LIMIT, MAX_POSITION_WEIGHT, MAX_SECTOR_WEIGHT, MIN_CASH_WEIGHT, PROBABILITY_CEILING
from desk.evidence.models import Document, Trust
from desk.market.stats import base_rate
from desk.market.universe import WATCHLIST
from desk.portfolio.risk import build_portfolio, max_drawdown
from desk.research.citations import Claim, verify
from desk.research.forecast import Factor, combine

DOC = Document(id="PX-TEST", ticker="TEST.NS", title="t", kind="price_stats", source_name="data", url=None,
               published_at=None, trust=Trust.DATA,
               text="Test Co last close Rs 1,234.50 on 2026-12-09. 20-day return +3.10% versus NIFTY 50 +1.20%.")


def claim(text: str, quote: str, doc_id: str = "PX-TEST") -> Claim:
    return verify(Claim(id="C1", agent="bull", claim=text, doc_id=doc_id, quote=quote, strength=2, stance="bull"),
                  {DOC.id: DOC})


# ---- citations -------------------------------------------------------------------
def test_exact_quote_with_matching_numbers_is_verified():
    assert claim("It returned 3.10% in 20 days, beating the NIFTY 50.", "20-day return +3.10% versus NIFTY 50 +1.20%").verified


def test_comma_and_currency_formatting_do_not_break_matching():
    assert claim("The stock closed at 1234.50.", "last close Rs 1,234.50 on 2026-12-09").verified


def test_invented_quote_is_discarded():
    c = claim("Profit fell sharply.", "net profit fell 42% in the quarter")
    assert not c.verified and "not found" in c.reason


def test_number_not_in_quote_is_discarded():
    c = claim("It returned 9.5% in 20 days.", "20-day return +3.10% versus NIFTY 50 +1.20%")
    assert not c.verified and "9.5" in c.reason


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
    assert br.windows == 5 and br.wins == 5
    assert 0.5 < br.shrunk < br.raw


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
    assert p["holdings"] == [] and p["cash_inr"] == p["capital_inr"]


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
    assert claim("Its 20‑day return was +3.10%.", "20‑day return +3.10% versus NIFTY 50 +1.20%").verified
