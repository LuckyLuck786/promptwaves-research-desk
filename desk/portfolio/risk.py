"""Risk-managed paper portfolio. Paper money only; nothing is ever traded.

Long-only, with position and sector caps, a drawdown limit, historical VaR and scenario stress tests.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from desk.config import (
    BENCHMARK_TICKER,
    COIN_FLIP,
    MAX_DRAWDOWN_LIMIT,
    MAX_POSITION_WEIGHT,
    MAX_SECTOR_WEIGHT,
    MIN_CASH_WEIGHT,
    PAPER_CAPITAL_INR,
    TRADING_DAYS_PER_YEAR,
    VAR_CONFIDENCE,
)
from desk.market.stats import annualised_vol, beta
from desk.market.universe import WATCHLIST

HORIZON_DAYS = 20
MIN_EDGE = 0.01  # ignore forecasts within one point of a coin flip
DRAWDOWN_SCALING_ROUNDS = 5

# Illustrative scenario assumptions: a market move (scaled by each stock's beta) plus sector-specific moves.
STRESS_SCENARIOS: dict[str, dict] = {
    "Market falls 10%": {"market": -0.10, "sectors": {}},
    "RBI hikes repo rate by 50 bps": {
        "market": -0.02,
        "sectors": {"Banking": -0.04, "Realty": -0.07, "Auto": -0.04, "FMCG": -0.01, "IT": 0.01},
    },
    "Crude oil jumps 25%": {
        "market": -0.02,
        "sectors": {"Energy": 0.03, "Auto": -0.04, "FMCG": -0.02, "Telecom": -0.01},
    },
    "Global tech sell-off": {"market": -0.03, "sectors": {"IT": -0.08}},
    "2020-style crash: market falls 30%": {"market": -0.30, "sectors": {}},
}


@dataclass
class Holding:
    """One paper position with its forecast, weight and size."""

    ticker: str
    symbol: str
    sector: str
    probability: float
    basis: str  # "researched" or "base rate only"
    weight: float
    price: float
    shares: int
    value_inr: float

    def to_dict(self) -> dict:
        """Return the holding as plain JSON-ready data."""
        return asdict(self)


def _cap_positions(w: pd.Series) -> pd.Series:
    return w.clip(upper=MAX_POSITION_WEIGHT)


def _cap_sectors(w: pd.Series, sectors: dict[str, str]) -> pd.Series:
    w = w.copy()
    for sector in {sectors[t] for t in w.index}:
        members = [t for t in w.index if sectors[t] == sector]
        total = w[members].sum()
        if total > MAX_SECTOR_WEIGHT:
            w[members] *= MAX_SECTOR_WEIGHT / total
    return w


def max_drawdown(returns: pd.Series) -> float:
    """Largest peak-to-trough fall of compounded returns, as a positive fraction."""
    wealth = (1 + returns).cumprod()
    return float((1 - wealth / wealth.cummax()).max()) if len(wealth) else 0.0


def target_weights(probabilities: dict[str, float], closes: pd.DataFrame) -> pd.Series:
    """Size by edge over a coin flip divided by volatility, then apply every limit."""
    sectors = {s.ticker: s.sector for s in WATCHLIST}
    edges = {t: p - COIN_FLIP for t, p in probabilities.items() if p - COIN_FLIP >= MIN_EDGE}
    if not edges:
        return pd.Series(dtype=float)
    raw = pd.Series({t: e / annualised_vol(closes[t]) for t, e in edges.items()})
    w = raw / raw.sum() * (1 - MIN_CASH_WEIGHT)
    return _cap_sectors(_cap_positions(w), sectors)


def build_portfolio(probabilities: dict[str, float], researched: set[str], closes: pd.DataFrame) -> dict:
    """Size the paper portfolio, enforce every limit, and report VaR and stress tests."""
    by_ticker = {s.ticker: s for s in WATCHLIST}
    w = target_weights(probabilities, closes)
    daily = closes.pct_change().dropna().tail(TRADING_DAYS_PER_YEAR)
    port = (daily[w.index] * w).sum(axis=1) if len(w) else pd.Series(0.0, index=daily.index)

    drawdown = max_drawdown(port)
    scaled_for_drawdown = drawdown > MAX_DRAWDOWN_LIMIT
    for _ in range(DRAWDOWN_SCALING_ROUNDS):  # compounding makes one proportional cut slightly short
        if drawdown <= MAX_DRAWDOWN_LIMIT:
            break
        w *= MAX_DRAWDOWN_LIMIT / drawdown
        port = (daily[w.index] * w).sum(axis=1)
        drawdown = max_drawdown(port)

    var_1d = float(-np.percentile(port, (1 - VAR_CONFIDENCE) * 100)) if len(w) else 0.0
    betas = {t: beta(closes[t], closes[BENCHMARK_TICKER]) for t in w.index}
    stress = []
    for name, sc in STRESS_SCENARIOS.items():
        pnl = sum(w[t] * (betas[t] * sc["market"] + sc["sectors"].get(by_ticker[t].sector, 0.0)) for t in w.index)
        stress.append(
            {
                "scenario": name,
                "pnl_pct": round(pnl * 100, 2),
                "pnl_inr": round(pnl * PAPER_CAPITAL_INR),
                "breaches_drawdown_limit": bool(-pnl > MAX_DRAWDOWN_LIMIT),
            }
        )

    holdings = []
    for t in w.sort_values(ascending=False).index:
        price = float(closes[t].dropna().iloc[-1])
        shares = math.floor(w[t] * PAPER_CAPITAL_INR / price)
        holdings.append(
            Holding(
                ticker=t,
                symbol=by_ticker[t].symbol,
                sector=by_ticker[t].sector,
                probability=round(probabilities[t], 3),
                basis="researched" if t in researched else "base rate only",
                weight=round(float(w[t]), 4),
                price=round(price, 2),
                shares=shares,
                value_inr=round(shares * price, 2),
            ).to_dict()
        )

    invested = sum(h["value_inr"] for h in holdings)
    sector_weights: dict[str, float] = {}
    for h in holdings:
        sector_weights[h["sector"]] = round(sector_weights.get(h["sector"], 0) + h["weight"], 4)
    largest = max((h["weight"] for h in holdings), default=0.0)
    return {
        "capital_inr": PAPER_CAPITAL_INR,
        "invested_inr": round(invested, 2),
        "cash_inr": round(PAPER_CAPITAL_INR - invested, 2),
        "holdings": holdings,
        "sector_weights": sector_weights,
        "limits": [
            {
                "limit": "Max single position",
                "max": MAX_POSITION_WEIGHT,
                "actual": round(largest, 4),
                "ok": bool(largest <= MAX_POSITION_WEIGHT + 1e-9),
            },
            {
                "limit": "Max single sector",
                "max": MAX_SECTOR_WEIGHT,
                "actual": max(sector_weights.values(), default=0.0),
                "ok": bool(max(sector_weights.values(), default=0.0) <= MAX_SECTOR_WEIGHT + 1e-9),
            },
            {
                "limit": "Min cash",
                "min": MIN_CASH_WEIGHT,
                "actual": round(1 - float(w.sum()), 4),
                "ok": bool(1 - float(w.sum()) >= MIN_CASH_WEIGHT - 1e-9),
            },
            {
                "limit": "Max drawdown (1-year backtest)",
                "max": MAX_DRAWDOWN_LIMIT,
                "actual": round(drawdown, 4),
                "ok": bool(drawdown <= MAX_DRAWDOWN_LIMIT + 1e-9),
            },
        ],
        "scaled_for_drawdown": bool(scaled_for_drawdown),
        "var_1d_pct": round(var_1d * 100, 2),
        "var_20d_pct": round(var_1d * math.sqrt(HORIZON_DAYS) * 100, 2),
        "var_confidence": VAR_CONFIDENCE,
        "stress_tests": stress,
    }
