"""Live Indian market data from Yahoo Finance via yfinance, with a short in-memory cache.

yfinance is blocking, so callers run these methods in a worker thread.
"""

from __future__ import annotations

import threading
import time
from typing import Any, Protocol

import pandas as pd
import yfinance as yf

from desk.config import BENCHMARK_TICKER, MARKET_CACHE_SECONDS, MAX_NEWS_PER_TICKER, PRICE_HISTORY_PERIOD
from desk.market.universe import WATCHLIST

SOURCE_NAME = "Yahoo Finance (yfinance)"


class MarketDataError(RuntimeError):
    """Raised when the data provider returns nothing usable."""


class Market(Protocol):
    """What the desk needs from a market data provider. Tests pass a fake."""

    def closes(self) -> pd.DataFrame: ...
    def profile(self, ticker: str) -> dict[str, Any]: ...
    def quarterly_income(self, ticker: str) -> pd.DataFrame: ...
    def news(self, ticker: str) -> list[dict[str, Any]]: ...


class YahooMarket:
    def __init__(self, cache_seconds: int = MARKET_CACHE_SECONDS) -> None:
        self._cache_seconds = cache_seconds
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}

    def _cached(self, key: str, fetch):
        with self._lock:
            hit = self._cache.get(key)
            if hit and time.time() - hit[0] < self._cache_seconds:
                return hit[1]
        value = fetch()
        with self._lock:
            self._cache[key] = (time.time(), value)
        return value

    def closes(self) -> pd.DataFrame:
        """Adjusted daily closes for the whole watchlist plus the benchmark, one request."""

        def fetch() -> pd.DataFrame:
            tickers = [s.ticker for s in WATCHLIST] + [BENCHMARK_TICKER]
            raw = yf.download(
                tickers, period=PRICE_HISTORY_PERIOD, interval="1d",
                auto_adjust=True, progress=False, threads=True,
            )
            if raw is None or raw.empty:
                raise MarketDataError("Yahoo Finance returned no price data.")
            closes = raw["Close"].dropna(how="all").ffill()
            missing = [t for t in tickers if t not in closes.columns or closes[t].dropna().empty]
            if missing:
                raise MarketDataError(f"No price data for: {', '.join(missing)}")
            return closes

        return self._cached("closes", fetch)

    def profile(self, ticker: str) -> dict[str, Any]:
        return self._cached(f"profile:{ticker}", lambda: yf.Ticker(ticker).info or {})

    def quarterly_income(self, ticker: str) -> pd.DataFrame:
        return self._cached(f"qis:{ticker}", lambda: yf.Ticker(ticker).quarterly_income_stmt)

    def news(self, ticker: str) -> list[dict[str, Any]]:
        return self._cached(f"news:{ticker}", lambda: (yf.Ticker(ticker).news or [])[:MAX_NEWS_PER_TICKER])
