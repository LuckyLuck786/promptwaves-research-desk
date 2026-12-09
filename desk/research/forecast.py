"""Turn the judge's weighed evidence into a probability.

The model never writes the number. It picks which verified claims matter and how much
(weight 1 to 3); the desk starts from the historical base rate and applies bounded,
trust-weighted shifts in log-odds. That keeps forecasts testable and hard to steer.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date, timedelta

from desk.clock import market_today
from desk.config import (
    BENCHMARK_NAME,
    COIN_FLIP,
    FORECAST_HORIZON_LABEL,
    LOGIT_STEP_PER_WEIGHT,
    MAX_TOTAL_LOGIT_SHIFT,
    PROBABILITY_CEILING,
    PROBABILITY_FLOOR,
)
from desk.evidence.models import Trust

HORIZON_CALENDAR_DAYS = 28
MAX_FACTOR_WEIGHT = 3
TRUST_MULTIPLIER = {Trust.DATA: 1.0, Trust.OFFICIAL: 1.0, Trust.MEDIA: 0.7, Trust.UNVERIFIED: 0.0}


@dataclass
class Factor:
    """One verified claim the judge weighted, and how far it moved the forecast."""

    claim_id: str
    direction: int  # +1 helps outperformance, -1 hurts it
    weight: int
    trust: Trust
    why: str
    shift_pp: float = 0.0  # filled in by `combine`

    def to_dict(self) -> dict:
        """Return this record as plain JSON-ready data."""
        return asdict(self)


@dataclass
class Forecast:
    """A dated, checkable probability that the stock beats the index."""

    ticker: str
    probability: float
    base_rate: float
    direction: str
    statement: str
    horizon: str
    made_on: str
    resolves_on: str
    factors: list[Factor]

    def to_dict(self) -> dict:
        """Return this record as plain JSON-ready data."""
        d = asdict(self)
        d["factors"] = [f.to_dict() for f in self.factors]
        return d


def _logit(p: float) -> float:
    return math.log(p / (1 - p))


def _sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def combine(base_rate: float, factors: list[Factor]) -> float:
    """Move the base rate by capped evidence shifts, clipped away from certainty."""
    raw = [
        f.direction * min(max(f.weight, 0), MAX_FACTOR_WEIGHT) * LOGIT_STEP_PER_WEIGHT * TRUST_MULTIPLIER[f.trust]
        for f in factors
    ]
    total = sum(raw)
    scale = MAX_TOTAL_LOGIT_SHIFT / abs(total) if abs(total) > MAX_TOTAL_LOGIT_SHIFT else 1.0
    start = _logit(base_rate)
    for f, r in zip(factors, raw, strict=True):
        f.shift_pp = round((_sigmoid(start + r * scale) - base_rate) * 100, 1)
    p = _sigmoid(start + total * scale)
    return min(max(p, PROBABILITY_FLOOR), PROBABILITY_CEILING)


def make_forecast(
    ticker: str, symbol: str, base_rate: float, factors: list[Factor], today: date | None = None
) -> Forecast:
    """Combine the base rate and weighted factors into a dated forecast."""
    p = combine(base_rate, factors)
    made = today or market_today()
    direction = "outperform" if p >= COIN_FLIP else "underperform"
    pct = round(p * 100)
    return Forecast(
        ticker=ticker,
        probability=round(p, 3),
        base_rate=round(base_rate, 3),
        direction=direction,
        statement=f"{pct}% chance {symbol} beats the {BENCHMARK_NAME} over the next {FORECAST_HORIZON_LABEL}",
        horizon=FORECAST_HORIZON_LABEL,
        made_on=made.isoformat(),
        resolves_on=(made + timedelta(days=HORIZON_CALENDAR_DAYS)).isoformat(),
        factors=factors,
    )
