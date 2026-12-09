"""Price statistics computed from daily closes. Pure functions, no network."""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from desk.config import COIN_FLIP, FORECAST_HORIZON_DAYS, PRIOR_PSEUDO_COUNTS, TRADING_DAYS_PER_YEAR

ONE_YEAR = TRADING_DAYS_PER_YEAR
VOL_WINDOW = 60


@dataclass(frozen=True)
class BaseRate:
    """How often the stock beat the index in past non-overlapping forecast windows."""
    wins: int
    windows: int

    @property
    def raw(self) -> float:
        """Unadjusted hit rate; a coin flip when there is no history."""
        return self.wins / self.windows if self.windows else COIN_FLIP

    @property
    def shrunk(self) -> float:
        """Historical hit rate pulled toward 50% so a short history cannot look certain."""
        return (self.wins + PRIOR_PSEUDO_COUNTS) / (self.windows + 2 * PRIOR_PSEUDO_COUNTS)


@dataclass(frozen=True)
class PriceStats:
    """Price, return and risk figures for one stock against the benchmark."""
    last_close: float
    last_date: str
    change_1d_pct: float
    return_20d_pct: float
    index_20d_pct: float
    return_60d_pct: float
    index_60d_pct: float
    high_52w: float
    low_52w: float
    volatility_pct: float
    beta: float
    base_rate: BaseRate


def pct_change(series: pd.Series, days: int) -> float:
    """Percent change over the last `days` trading days."""
    s = series.dropna()
    if len(s) <= days:
        raise ValueError(f"Need more than {days} closes, got {len(s)}")
    return (s.iloc[-1] / s.iloc[-1 - days] - 1) * 100


def annualised_vol(series: pd.Series, window: int = VOL_WINDOW) -> float:
    """Annualised standard deviation of daily returns over the last `window` days."""
    daily = series.dropna().pct_change().dropna().tail(window)
    return float(daily.std() * math.sqrt(TRADING_DAYS_PER_YEAR))


def beta(stock: pd.Series, index: pd.Series, window: int = ONE_YEAR) -> float:
    """Sensitivity of the stock's daily returns to the index over the last `window` days."""
    joined = pd.concat([stock, index], axis=1).dropna().pct_change().dropna().tail(window)
    var = joined.iloc[:, 1].var()
    return float(joined.iloc[:, 0].cov(joined.iloc[:, 1]) / var) if var else 1.0


def base_rate(stock: pd.Series, index: pd.Series, horizon: int = FORECAST_HORIZON_DAYS) -> BaseRate:
    """Share of past non-overlapping windows in which the stock beat the index."""
    joined = pd.concat([stock, index], axis=1).dropna()
    s, i = joined.iloc[:, 0].to_numpy(), joined.iloc[:, 1].to_numpy()
    wins = windows = 0
    end = len(joined) - 1
    while end - horizon >= 0:
        start = end - horizon
        if s[end] / s[start] > i[end] / i[start]:
            wins += 1
        windows += 1
        end = start
    return BaseRate(wins=wins, windows=windows)


def price_stats(stock: pd.Series, index: pd.Series) -> PriceStats:
    """Compute every price statistic the desk shows and cites for one stock."""
    s = stock.dropna()
    year = s.tail(ONE_YEAR)
    return PriceStats(
        last_close=float(s.iloc[-1]),
        last_date=s.index[-1].strftime("%Y-%m-%d"),
        change_1d_pct=pct_change(s, 1),
        return_20d_pct=pct_change(s, FORECAST_HORIZON_DAYS),
        index_20d_pct=pct_change(index, FORECAST_HORIZON_DAYS),
        return_60d_pct=pct_change(s, 60),
        index_60d_pct=pct_change(index, 60),
        high_52w=float(year.max()),
        low_52w=float(year.min()),
        volatility_pct=annualised_vol(s) * 100,
        beta=beta(s, index),
        base_rate=base_rate(s, index),
    )
