"""Turn raw market data into citable documents with stable ids."""

from __future__ import annotations

from datetime import date
from typing import Any

import pandas as pd

from desk.clock import market_today
from desk.config import BENCHMARK_NAME
from desk.evidence.models import Document, Trust
from desk.evidence.sources import classify
from desk.market.prices import SOURCE_NAME
from desk.market.stats import PriceStats
from desk.market.universe import Stock
from desk.safety.injection import clean_text

CRORE = 10_000_000
STALE_RESULTS_DAYS = 200  # a quarter is reported within ~45 days, so older than this means the feed is behind
# Row in the data source -> label. Net interest income only means something for lenders.
RESULT_ROWS = {
    "Total Revenue": "Total revenue",
    "Net Interest Income": "Net interest income",
    "Operating Income": "Operating income",
    "Net Income": "Net income",
}
LENDER_ONLY_ROWS = {"Net Interest Income"}
LENDER_SECTORS = {"Banking"}


def _inr(value: float) -> str:
    return f"Rs {value:,.2f}"


def _crore(value: float) -> str:
    return f"Rs {value / CRORE:,.0f} crore"


def price_document(stock: Stock, st: PriceStats) -> Document:
    """Price, return, volatility and beta figures as one citable document."""
    # The past-window record is left out on purpose: it is the forecast's starting point
    # (the base rate), so letting agents cite it as evidence would count it twice.
    text = (
        f"{stock.name} ({stock.symbol}) last close {_inr(st.last_close)} on {st.last_date}. "
        f"1-day change {st.change_1d_pct:+.2f}%. "
        f"20-day return {st.return_20d_pct:+.2f}% versus {BENCHMARK_NAME} {st.index_20d_pct:+.2f}%. "
        f"60-day return {st.return_60d_pct:+.2f}% versus {BENCHMARK_NAME} {st.index_60d_pct:+.2f}%. "
        f"52-week high {_inr(st.high_52w)} and 52-week low {_inr(st.low_52w)}. "
        f"Annualised volatility over 60 days {st.volatility_pct:.1f}%. "
        f"Beta to {BENCHMARK_NAME} over 1 year {st.beta:.2f}."
    )
    return Document(
        id=f"PX-{stock.symbol}",
        ticker=stock.ticker,
        title=f"{stock.symbol} price and risk statistics",
        text=text,
        source_name=f"{SOURCE_NAME}, NSE daily closes",
        url=f"https://finance.yahoo.com/quote/{stock.ticker}",
        published_at=st.last_date,
        kind="price_stats",
        trust=Trust.DATA,
    )


def profile_document(stock: Stock, info: dict[str, Any], today: date | None = None) -> Document | None:
    """Company size and valuation ratios, or None if the source has none."""
    as_of = (today or market_today()).isoformat()
    parts: list[str] = []
    if info.get("industry"):
        parts.append(f"{stock.name} operates in {info.get('sector', stock.sector)}, industry {info['industry']}.")
    if info.get("marketCap"):
        parts.append(f"Market capitalisation {_crore(info['marketCap'])}.")
    ratios = (
        ("trailingPE", "Trailing P/E ratio", "{:.1f}"),
        ("forwardPE", "Forward P/E ratio", "{:.1f}"),
        ("priceToBook", "Price to book ratio", "{:.2f}"),
    )
    for key, label, fmt in ratios:
        if isinstance(info.get(key), (int, float)):
            parts.append(f"{label} {fmt.format(info[key])}.")
    percents = (
        ("returnOnEquity", "Return on equity"),
        ("profitMargins", "Net profit margin"),
        ("revenueGrowth", "Year-on-year revenue growth"),
        ("earningsGrowth", "Year-on-year earnings growth"),
    )
    for key, label in percents:
        if isinstance(info.get(key), (int, float)):
            parts.append(f"{label} {info[key] * 100:.1f}%.")
    if not parts:
        return None
    parts.append(f"Snapshot fetched on {as_of}.")
    return Document(
        id=f"PF-{stock.symbol}",
        ticker=stock.ticker,
        title=f"{stock.symbol} company profile and ratios",
        text=" ".join(parts),
        source_name=f"{SOURCE_NAME}, company profile",
        url=f"https://finance.yahoo.com/quote/{stock.ticker}/key-statistics",
        published_at=as_of,
        kind="profile",
        trust=Trust.DATA,
    )


def results_document(stock: Stock, income: pd.DataFrame, today: date | None = None) -> Document | None:
    """Describe the last two quarters' results, one figure per sentence, flagged if stale."""
    if income is None or income.empty:
        return None
    rows = [
        r for r in RESULT_ROWS if r in income.index and (r not in LENDER_ONLY_ROWS or stock.sector in LENDER_SECTORS)
    ]
    quarters = list(income.columns)[:2]
    # One figure per sentence so each can be quoted on its own.
    sentences = [
        f"{RESULT_ROWS[r]} for the quarter ended {pd.Timestamp(q).strftime('%Y-%m-%d')} was {_crore(income.loc[r, q])}."
        for q in quarters
        for r in rows
        if pd.notna(income.loc[r, q])
    ]
    if not sentences:
        return None
    latest = pd.Timestamp(quarters[0]).date()
    age_days = ((today or market_today()) - latest).days
    flags = []
    title = f"{stock.symbol} quarterly results (latest {latest.isoformat()})"
    if age_days > STALE_RESULTS_DAYS:
        months = age_days // 30
        sentences.append(f"These are the newest figures the data source has; they are about {months} months old.")
        flags.append(f"Stale: latest reported quarter is about {months} months old")
        title += f", about {months} months old"
    return Document(
        id=f"QR-{stock.symbol}",
        ticker=stock.ticker,
        title=title,
        text=" ".join(sentences),
        source_name=f"{SOURCE_NAME}, quarterly income statement",
        url=f"https://finance.yahoo.com/quote/{stock.ticker}/financials",
        published_at=latest.isoformat(),
        kind="results",
        trust=Trust.DATA,
        flags=flags,
    )


def news_documents(stock: Stock, items: list[dict[str, Any]]) -> list[Document]:
    """One document per news item, trust-tiered by the link's domain."""
    docs = []
    for n, item in enumerate(items, start=1):
        content = item.get("content") or {}
        title = clean_text(content.get("title") or "")
        if not title:
            continue
        summary = clean_text(content.get("summary") or "")
        url = (content.get("canonicalUrl") or {}).get("url") or (content.get("clickThroughUrl") or {}).get("url")
        provider = (content.get("provider") or {}).get("displayName") or "Unknown publisher"
        trust, flags = classify(provider, url)
        docs.append(
            Document(
                id=f"NW-{stock.symbol}-{n}",
                ticker=stock.ticker,
                title=title,
                text=f"{title}. {summary}".strip(),
                source_name=provider,
                url=url,
                published_at=(content.get("pubDate") or "")[:10] or None,
                kind="news",
                trust=trust,
                flags=flags,
            )
        )
    return docs
