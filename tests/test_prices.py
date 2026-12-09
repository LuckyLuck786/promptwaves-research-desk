import re

import pandas as pd
import pytest

from desk.config import BENCHMARK_TICKER, MAX_NEWS_PER_TICKER
from desk.market import prices
from desk.market.prices import MarketDataError, YahooMarket
from desk.market.universe import WATCHLIST

TICKERS = [s.ticker for s in WATCHLIST] + [BENCHMARK_TICKER]


class FakeYF:
    """Stands in for the yfinance module and counts network calls."""

    def __init__(self, frame: pd.DataFrame | None) -> None:
        self.frame = frame
        self.calls = 0

    def download(self, tickers, **_):
        self.calls += 1
        return self.frame

    def Ticker(self, ticker):  # noqa: N802 - mirrors the yfinance name
        self.calls += 1
        news = [{"content": {"title": f"item {n}"}} for n in range(MAX_NEWS_PER_TICKER + 5)]
        return type("T", (), {"info": {"sector": "IT"}, "quarterly_income_stmt": pd.DataFrame(), "news": news})()


def closes_frame(tickers: list[str]) -> pd.DataFrame:
    dates = pd.bdate_range(end="2026-12-09", periods=5)
    cols = pd.MultiIndex.from_product([["Close"], tickers])
    return pd.DataFrame([[100.0 + i] * len(tickers) for i in range(5)], index=dates, columns=cols)


def test_closes_are_fetched_once_then_served_from_cache(monkeypatch):
    fake = FakeYF(closes_frame(TICKERS))
    monkeypatch.setattr(prices, "yf", fake)
    market = YahooMarket(cache_seconds=60)
    first = market.closes()
    assert list(first.columns) == TICKERS
    assert market.closes() is first
    assert fake.calls == 1


def test_missing_or_empty_price_data_fails_loudly(monkeypatch):
    monkeypatch.setattr(prices, "yf", FakeYF(None))
    with pytest.raises(MarketDataError, match="no price data"):
        YahooMarket().closes()
    monkeypatch.setattr(prices, "yf", FakeYF(closes_frame(TICKERS[:-1])))
    with pytest.raises(MarketDataError, match=re.escape(BENCHMARK_TICKER)):
        YahooMarket().closes()


def test_profile_results_and_news_are_cached_and_news_is_capped(monkeypatch):
    fake = FakeYF(None)
    monkeypatch.setattr(prices, "yf", fake)
    market = YahooMarket(cache_seconds=60)
    ticker = WATCHLIST[0].ticker
    assert market.profile(ticker) == {"sector": "IT"}
    assert market.profile(ticker) == {"sector": "IT"}
    assert market.quarterly_income(ticker).empty
    assert len(market.news(ticker)) == MAX_NEWS_PER_TICKER
    assert fake.calls == 3
