"""The stocks the desk covers. NSE tickers use the Yahoo Finance `.NS` suffix."""

from __future__ import annotations

from dataclasses import dataclass

MARKET_WIDE = "MARKET"


@dataclass(frozen=True)
class Stock:
    ticker: str
    name: str
    sector: str

    @property
    def symbol(self) -> str:
        return self.ticker.removesuffix(".NS")


WATCHLIST: tuple[Stock, ...] = (
    Stock("RELIANCE.NS", "Reliance Industries", "Energy"),
    Stock("TCS.NS", "Tata Consultancy Services", "IT"),
    Stock("INFY.NS", "Infosys", "IT"),
    Stock("HDFCBANK.NS", "HDFC Bank", "Banking"),
    Stock("ICICIBANK.NS", "ICICI Bank", "Banking"),
    Stock("SBIN.NS", "State Bank of India", "Banking"),
    Stock("BHARTIARTL.NS", "Bharti Airtel", "Telecom"),
    Stock("ITC.NS", "ITC", "FMCG"),
    Stock("HINDUNILVR.NS", "Hindustan Unilever", "FMCG"),
    Stock("SUNPHARMA.NS", "Sun Pharmaceutical", "Pharma"),
    Stock("MARUTI.NS", "Maruti Suzuki", "Auto"),
    Stock("DLF.NS", "DLF", "Realty"),
)

BY_TICKER: dict[str, Stock] = {s.ticker: s for s in WATCHLIST}


def get_stock(ticker: str) -> Stock:
    try:
        return BY_TICKER[ticker]
    except KeyError:
        raise KeyError(f"{ticker} is not on the watchlist") from None
