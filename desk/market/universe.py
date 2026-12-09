"""The stocks the desk covers. NSE tickers use the Yahoo Finance `.NS` suffix."""

from __future__ import annotations

from dataclasses import dataclass, field

MARKET_WIDE = "MARKET"


@dataclass(frozen=True)
class Stock:
    ticker: str
    name: str
    sector: str
    aliases: tuple[str, ...] = field(default=())  # short names the press uses, e.g. "Sun Pharma"

    @property
    def symbol(self) -> str:
        return self.ticker.removesuffix(".NS")

    @property
    def names(self) -> list[str]:
        return [self.name, self.symbol, *self.aliases]


WATCHLIST: tuple[Stock, ...] = (
    Stock("RELIANCE.NS", "Reliance Industries", "Energy", ("Reliance", "RIL")),
    Stock("TCS.NS", "Tata Consultancy Services", "IT", ("Tata Consultancy",)),
    Stock("INFY.NS", "Infosys", "IT"),
    Stock("HDFCBANK.NS", "HDFC Bank", "Banking"),
    Stock("ICICIBANK.NS", "ICICI Bank", "Banking"),
    Stock("SBIN.NS", "State Bank of India", "Banking", ("SBI",)),
    Stock("BHARTIARTL.NS", "Bharti Airtel", "Telecom", ("Airtel",)),
    Stock("ITC.NS", "ITC", "FMCG"),
    Stock("HINDUNILVR.NS", "Hindustan Unilever", "FMCG", ("HUL",)),
    Stock("SUNPHARMA.NS", "Sun Pharmaceutical", "Pharma", ("Sun Pharma",)),
    Stock("MARUTI.NS", "Maruti Suzuki", "Auto", ("Maruti",)),
    Stock("DLF.NS", "DLF", "Realty"),
)

BY_TICKER: dict[str, Stock] = {s.ticker: s for s in WATCHLIST}


def get_stock(ticker: str) -> Stock:
    try:
        return BY_TICKER[ticker]
    except KeyError:
        raise KeyError(f"{ticker} is not on the watchlist") from None
