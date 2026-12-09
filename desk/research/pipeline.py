"""The research desk: gather evidence, screen it, run the debate, forecast, explain and keep the results."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from pathlib import Path
from typing import Any

from desk.clock import market_today
from desk.config import BENCHMARK_TICKER, FEED_MAX_ITEMS, REUSE_UNCHANGED_SECONDS
from desk.evidence.builders import news_documents, price_document, profile_document, results_document
from desk.evidence.models import Document
from desk.evidence.sentiment import sentiment_document
from desk.evidence.sources import classify
from desk.market.prices import Market
from desk.market.stats import PriceStats, price_stats
from desk.market.universe import MARKET_WIDE, WATCHLIST, Stock, get_stock
from desk.research import debate, store
from desk.research.forecast import make_forecast
from desk.research.languages import LANGUAGES
from desk.research.llm import LLMError, LLMRouter, Usage
from desk.research.report import (
    age_seconds,
    build_report,
    factors_from_judge,
    fingerprint,
    stats_dict,
    usage_totals,
)
from desk.safety.injection import clean_text
from desk.safety.manipulation import screen

__all__ = ["LANGUAGES", "Desk", "FeedFullError"]

LEDGER_FIELDS = ("ticker", "probability", "base_rate", "statement", "made_on", "resolves_on")
log = logging.getLogger(__name__)


class FeedFullError(RuntimeError):
    """Raised when the live feed holds the maximum number of items."""


class Desk:
    """The research desk: screens evidence, runs the debate and keeps the results, saved to a file if configured."""

    def __init__(self, market: Market, llm: LLMRouter | None, state_path: Path | None = None) -> None:
        self.market = market
        self.llm = llm
        self.feed: list[tuple[Document, str]] = []  # unscreened document + raw submitted text
        self.results: dict[str, dict[str, Any]] = {}
        self.ledger: list[dict[str, Any]] = []
        self._next_feed_id = 1
        self._lock = asyncio.Lock()
        self._state_path = state_path
        saved = store.load(state_path) if state_path else None
        if saved:
            self.feed, self.results, self.ledger = saved.feed, saved.results, saved.ledger
            self._next_feed_id = saved.next_feed_id

    async def _save(self) -> None:
        """Write the live state to the state file, if there is one. Callers hold the lock.

        A failed write is logged, not raised: the change the user made has already happened in memory.
        """
        if self._state_path is None:
            return
        text = store.encode(store.Snapshot(self.feed, self.results, self.ledger, self._next_feed_id))
        try:
            await asyncio.to_thread(store.write, self._state_path, text)
        except OSError:
            log.exception("Could not save live state to %s", self._state_path)

    # ---- market data -------------------------------------------------------
    async def _stats(self, ticker: str) -> PriceStats:
        closes = await asyncio.to_thread(self.market.closes)
        return price_stats(closes[ticker], closes[BENCHMARK_TICKER])

    async def watchlist(self) -> list[dict[str, Any]]:
        """Return price, base rate and latest forecast for every watchlist stock."""
        closes = await asyncio.to_thread(self.market.closes)
        rows = []
        for s in WATCHLIST:
            last = self.results.get(s.ticker)
            rows.append(
                {
                    "ticker": s.ticker,
                    "symbol": s.symbol,
                    "name": s.name,
                    "sector": s.sector,
                    **stats_dict(price_stats(closes[s.ticker], closes[BENCHMARK_TICKER])),
                    "probability": last["forecast"]["probability"] if last else None,
                }
            )
        return rows

    async def _company_documents(self, stock: Stock, stats: PriceStats) -> tuple[list[Document], list[str]]:
        fetched = await asyncio.gather(
            asyncio.to_thread(self.market.profile, stock.ticker),
            asyncio.to_thread(self.market.quarterly_income, stock.ticker),
            asyncio.to_thread(self.market.news, stock.ticker),
            return_exceptions=True,
        )
        warnings = [
            f"{label} unavailable: {type(r).__name__}: {r}"
            for label, r in zip(("Company profile", "Quarterly results", "News"), fetched, strict=True)
            if isinstance(r, Exception)
        ]
        info, income, news = (None if isinstance(r, Exception) else r for r in fetched)
        docs = [price_document(stock, stats)]
        docs += [d for d in (profile_document(stock, info or {}), results_document(stock, income)) if d]
        docs += news_documents(stock, news or [])
        return docs, warnings

    # ---- live feed ---------------------------------------------------------
    def _feed_for(self, ticker: str) -> list[tuple[Document, str]]:
        return [(d, raw) for d, raw in self.feed if d.ticker in (ticker, MARKET_WIDE)]

    def _screen_pool(
        self, stock: Stock, company: list[Document], feed: list[tuple[Document, str]], stats: PriceStats
    ) -> list[Document]:
        """Screen copies so shared feed items are not mutated by one ticker's context."""
        feed_docs = [replace(d, flags=list(d.flags)) for d, _ in feed]
        pool = company + feed_docs
        names = stock.names
        for d in company:
            screen(d, pool, names, stats.change_1d_pct)
        for d, (_, raw) in zip(feed_docs, feed, strict=True):
            market_wide = d.ticker == MARKET_WIDE
            screen(d, pool, [] if market_wide else names, None if market_wide else stats.change_1d_pct, raw_text=raw)
        return pool

    async def add_feed_item(self, title: str, body: str, source_name: str, url: str | None, ticker: str) -> Document:
        """Add an item to the live feed and screen it straight away."""
        if len(self.feed) >= FEED_MAX_ITEMS:
            raise FeedFullError(f"Feed holds at most {FEED_MAX_ITEMS} items.")
        if ticker != MARKET_WIDE:
            get_stock(ticker)
        trust, flags = classify(source_name, url)
        async with self._lock:
            doc = Document(
                id=f"FD-{self._next_feed_id}",
                ticker=ticker,
                title=clean_text(title) or "(untitled)",
                text=clean_text(f"{title}. {body}"),
                source_name=clean_text(source_name) or "(unnamed)",
                url=url,
                published_at=market_today().isoformat(),
                kind="feed",
                trust=trust,
                flags=flags,
            )
            self._next_feed_id += 1
            self.feed.append((doc, f"{title}\n{body}"))
            await self._save()
        return await self.screen_feed_item(doc.id)

    async def screen_feed_item(self, doc_id: str) -> Document:
        """Re-screen one feed item against the current evidence for its stock."""
        doc = next(d for d, _ in self.feed if d.id == doc_id)
        target = WATCHLIST[0].ticker if doc.ticker == MARKET_WIDE else doc.ticker
        stock = get_stock(target)
        stats = await self._stats(target)
        company, _ = await self._company_documents(stock, stats) if doc.ticker != MARKET_WIDE else ([], [])
        pool = self._screen_pool(stock, company, self._feed_for(target), stats)
        return next(d for d in pool if d.id == doc_id)

    async def screened_feed(self) -> list[dict[str, Any]]:
        """Return every feed item with its current screening verdict."""
        return [(await self.screen_feed_item(d.id)).to_dict() for d, _ in list(self.feed)]

    # ---- analysis ----------------------------------------------------------
    def _require_llm(self) -> LLMRouter:
        if self.llm is None:
            raise LLMError("No LLM configured. Set GROQ_API_KEY, GEMINI_API_KEY and/or AI_GATEWAY_API_KEY.")
        return self.llm

    async def analyze(self, ticker: str) -> dict[str, Any]:
        """Run the full research cycle for one stock and store the report."""
        llm = self._require_llm()
        stock = get_stock(ticker)
        stats = await self._stats(ticker)
        company, warnings = await self._company_documents(stock, stats)
        pool = self._screen_pool(stock, company, self._feed_for(ticker), stats)
        evidence_fingerprint = fingerprint(pool)
        previous = self.results.get(ticker)
        if (
            previous
            and previous["evidence_fingerprint"] == evidence_fingerprint
            and age_seconds(previous) < REUSE_UNCHANGED_SECONDS
        ):
            return {**previous, "reused": True}
        run = debate.Run(stock=stock, stats=stats, pool=pool, previous=previous, warnings=warnings)
        tone = sentiment_document(stock, run.accepted)  # after screening, so rejected hype cannot sway it
        if tone:
            pool.append(tone)

        claims, rebuttals = await debate.debate(llm, run)
        verified = [c for c in claims + rebuttals if c.verified]
        verdict = await debate.judge(llm, run, verified)
        factors = factors_from_judge(verdict, {c.id: c for c in verified}, run.docs, warnings)
        forecast = make_forecast(ticker, stock.symbol, stats.base_rate.shrunk, factors)
        report = build_report(run, verdict, forecast, claims, rebuttals)
        report["evidence_fingerprint"] = evidence_fingerprint
        report["models"] = llm.describe()
        try:
            report["explanations"]["en"] = await debate.explain(llm, report, "en", run.usages)
        except LLMError as exc:  # the forecast stands on its own; the summary can be retried from the UI
            warnings.append(f"Plain-language summary failed: {exc}")
        report["usage"] = [u.to_dict() for u in run.usages]
        report["usage_totals"] = usage_totals(run.usages)
        async with self._lock:
            self.results[ticker] = report
            self.ledger.append({k: report["forecast"][k] for k in LEDGER_FIELDS})
            await self._save()
        return report

    async def explain(self, ticker: str, lang: str) -> dict[str, Any]:
        """Return the plain-language explanation of the stored report in one language, writing it if needed."""
        report = self.results.get(ticker)
        if report is None:
            raise KeyError(f"Run an analysis for {ticker} first.")
        if lang not in report["explanations"]:
            usages: list[Usage] = []
            explanation = await debate.explain(self._require_llm(), report, lang, usages)
            async with self._lock:
                report["explanations"][lang] = explanation
                report["usage"] += [u.to_dict() for u in usages]
                report["usage_totals"] = usage_totals([Usage(**u) for u in report["usage"]])
                await self._save()
        return report["explanations"][lang]
