"""The research desk: gather evidence, screen it, debate, verify citations, judge, forecast, explain."""

from __future__ import annotations

import asyncio
import hashlib
import itertools
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any

from desk.config import BENCHMARK_NAME, BENCHMARK_TICKER, FEED_MAX_ITEMS, REUSE_UNCHANGED_SECONDS
from desk.evidence.builders import news_documents, price_document, profile_document, results_document
from desk.evidence.models import Document, Verdict
from desk.evidence.sentiment import sentiment_document
from desk.evidence.sources import classify
from desk.market.prices import Market
from desk.market.stats import COIN_FLIP_BRIER, PriceStats, price_stats
from desk.market.universe import MARKET_WIDE, WATCHLIST, Stock, get_stock
from desk.research import agents
from desk.research.citations import Claim, verify
from desk.research.cost import run_cost
from desk.research.forecast import Factor, Forecast, make_forecast
from desk.research.llm import LLMError, LLMRouter, Usage
from desk.safety.guardrails import DISCLOSURE, enforce
from desk.safety.injection import clean_text
from desk.safety.manipulation import screen


@dataclass(frozen=True)
class Language:
    """A language the plain-language explanation can be written in."""

    label: str  # the language's own name, shown on its button
    prompt: str  # how the explainer is told to write
    script: str = ""  # Unicode range of its script; empty for English

    def written_in(self, text: str) -> bool:
        """True when the text is mostly in this language's script (names and tickers may stay in Latin)."""
        if not self.script:
            return True
        return len(re.findall(f"[{self.script}]", text)) > len(re.findall("[A-Za-z]", text))


_KEEP = "keep company names, ticker symbols and every number exactly as given"
DEVANAGARI, BENGALI, TAMIL, TELUGU = "\u0900-\u097f", "\u0980-\u09ff", "\u0b80-\u0bff", "\u0c00-\u0c7f"
LANGUAGES = {
    "en": Language("English", "English"),
    "hi": Language("हिन्दी", f"Hindi (Devanagari script, simple everyday Hindi; {_KEEP})", DEVANAGARI),
    "bn": Language("বাংলা", f"Bengali (Bengali script, simple everyday Bengali; {_KEEP})", BENGALI),
    "mr": Language("मराठी", f"Marathi (Devanagari script, simple everyday Marathi; {_KEEP})", DEVANAGARI),
    "ta": Language("தமிழ்", f"Tamil (Tamil script, simple everyday Tamil; {_KEEP})", TAMIL),
    "te": Language("తెలుగు", f"Telugu (Telugu script, simple everyday Telugu; {_KEEP})", TELUGU),
}
EXPLAIN_ATTEMPTS = 2  # a reply in the wrong language is asked for once more, then refused
DIRECTIONS = {"up": 1, "down": -1}
LEDGER_FIELDS = ("ticker", "probability", "base_rate", "statement", "made_on", "resolves_on")


class FeedFullError(RuntimeError):
    """Raised when the live feed holds the maximum number of items."""

    pass


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class Desk:
    """The research desk: screens evidence, runs the debate and keeps results in memory."""

    def __init__(self, market: Market, llm: LLMRouter | None) -> None:
        self.market = market
        self.llm = llm
        self.feed: list[tuple[Document, str]] = []  # unscreened document + raw submitted text
        self.results: dict[str, dict[str, Any]] = {}
        self.ledger: list[dict[str, Any]] = []
        self._ids = itertools.count(1)
        self._lock = asyncio.Lock()

    # ---- market data -------------------------------------------------------
    async def _stats(self, ticker: str) -> PriceStats:
        closes = await asyncio.to_thread(self.market.closes)
        return price_stats(closes[ticker], closes[BENCHMARK_TICKER])

    async def watchlist(self) -> list[dict[str, Any]]:
        """Price, base rate and latest forecast for every watchlist stock."""
        closes = await asyncio.to_thread(self.market.closes)
        rows = []
        for s in WATCHLIST:
            st = price_stats(closes[s.ticker], closes[BENCHMARK_TICKER])
            last = self.results.get(s.ticker)
            rows.append(
                {
                    "ticker": s.ticker,
                    "symbol": s.symbol,
                    "name": s.name,
                    "sector": s.sector,
                    "last_close": round(st.last_close, 2),
                    "last_date": st.last_date,
                    "change_1d_pct": round(st.change_1d_pct, 2),
                    "return_20d_pct": round(st.return_20d_pct, 2),
                    "index_20d_pct": round(st.index_20d_pct, 2),
                    "base_rate": round(st.base_rate.shrunk, 3),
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
        raw = f"{title}\n{body}"
        doc = Document(
            id=f"FD-{next(self._ids)}",
            ticker=ticker,
            title=clean_text(title) or "(untitled)",
            text=clean_text(f"{title}. {body}"),
            source_name=clean_text(source_name) or "(unnamed)",
            url=url,
            published_at=_now()[:10],
            kind="feed",
            trust=trust,
            flags=flags,
        )
        async with self._lock:
            self.feed.append((doc, raw))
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
        """Every feed item with its current screening verdict."""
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
        fingerprint = _fingerprint(pool)
        previous = self.results.get(ticker)
        if (
            previous
            and previous["evidence_fingerprint"] == fingerprint
            and _age_seconds(previous) < REUSE_UNCHANGED_SECONDS
        ):
            return {**previous, "reused": True}
        run = _Run(stock=stock, stats=stats, pool=pool, previous=previous, warnings=warnings)
        tone = sentiment_document(stock, run.accepted)  # after screening, so rejected hype cannot sway it
        if tone:
            pool.append(tone)

        claims, rebuttals = await self._debate(llm, run)
        verified = [c for c in claims + rebuttals if c.verified]
        judge = await self._judge(llm, run, verified)
        factors = _factors(judge, {c.id: c for c in verified}, run.docs, warnings)
        forecast = make_forecast(ticker, stock.symbol, stats.base_rate.shrunk, factors)
        report = _report(run, judge, forecast, claims, rebuttals)
        report["evidence_fingerprint"] = fingerprint
        report["models"] = llm.describe()
        try:
            report["explanations"]["en"] = await self._explain(llm, report, "en", run.usages)
        except LLMError as exc:  # the forecast stands on its own; the summary can be retried from the UI
            warnings.append(f"Plain-language summary failed: {exc}")
        report["usage"] = [u.to_dict() for u in run.usages]
        report["usage_totals"] = _usage_totals(run.usages)
        async with self._lock:
            self.results[ticker] = report
            self.ledger.append({k: report["forecast"][k] for k in LEDGER_FIELDS})
        return report

    async def _debate(self, llm: LLMRouter, run: _Run) -> tuple[list[Claim], list[Claim]]:
        """Bull, bear and skeptic each make claims; then bull and bear rebut each other's verified claims."""
        ids = itertools.count(1)
        evidence = agents.evidence_block(run.accepted)
        claims = await self._opening_claims(llm, run, evidence, ids)
        rebuttals = await self._rebuttals(llm, run, evidence, [c for c in claims if c.verified], ids)
        return claims, rebuttals

    async def _opening_claims(self, llm: LLMRouter, run: _Run, evidence: str, ids: Iterator[int]) -> list[Claim]:
        replies = await asyncio.gather(
            *(llm.json(r.name, r.provider, *agents.debate_prompt(r, run.stock, evidence)) for r in agents.DEBATERS),
            return_exceptions=True,
        )
        claims: list[Claim] = []
        for role, reply in zip(agents.DEBATERS, replies, strict=True):
            if isinstance(reply, Exception):
                run.warnings.append(f"{role.title} failed: {reply}")
                continue
            data, usage = reply
            run.usages.append(usage)
            raws = (data.get("claims") or [])[: agents.CLAIMS_PER_AGENT[1]]
            claims.extend(verify(_claim(f"C{next(ids)}", role.name, raw, stance=role.name), run.docs) for raw in raws)
        if not claims:
            raise LLMError("Every debate agent failed: " + "; ".join(run.warnings))
        return claims

    async def _rebuttals(
        self, llm: LLMRouter, run: _Run, evidence: str, verified: list[Claim], ids: Iterator[int]
    ) -> list[Claim]:
        pairs = [(agents.BULL, "bear"), (agents.BEAR, "bull")]
        jobs = [(role, [c for c in verified if c.agent == opponent]) for role, opponent in pairs]
        jobs = [(role, opposing) for role, opposing in jobs if opposing]
        replies = await asyncio.gather(
            *(
                llm.json(f"{r.name} rebuttal", r.provider, *agents.rebuttal_prompt(r, run.stock, evidence, opposing))
                for r, opposing in jobs
            ),
            return_exceptions=True,
        )
        rebuttals: list[Claim] = []
        for (role, opposing), reply in zip(jobs, replies, strict=True):
            if isinstance(reply, Exception):
                run.warnings.append(f"{role.title} rebuttal failed: {reply}")
                continue
            data, usage = reply
            run.usages.append(usage)
            raws = (data.get("rebuttals") or [])[: agents.MAX_REBUTTALS]
            rebuttals.extend(_rebuttal(f"R{next(ids)}", role.name, raw, opposing, run.docs) for raw in raws)
        return rebuttals

    async def _judge(self, llm: LLMRouter, run: _Run, verified: list[Claim]) -> dict[str, Any]:
        """Ask the judge to weigh the verified claims, starting from the historical base rate."""
        br = run.stats.base_rate
        base_text = (
            f"beat the {BENCHMARK_NAME} in {br.wins} of {br.windows} past 20-day windows; "
            f"shrunk toward 50% this is {br.shrunk:.0%}"
        )
        prompt = agents.judge_prompt(
            run.stock,
            base_text,
            [c for c in verified if c.stance != "rebuttal"],
            [c for c in verified if c.stance == "rebuttal"],
            run.screening_notes,
            run.change_notes,
        )
        judge, usage = await llm.json("judge", agents.JUDGE_PROVIDER, *prompt, lead_model=llm.judge_model)
        run.usages.append(usage)
        return judge

    async def _explain(self, llm: LLMRouter, report: dict[str, Any], lang: str, usages: list[Usage]) -> dict[str, Any]:
        claims = {c["id"]: c["claim"] for c in report["claims"] + report["rebuttals"]}
        payload = {
            "stock": f"{report['name']} ({report['symbol']})",
            "forecast": report["forecast"]["statement"],
            "historical_base_rate": f"{report['forecast']['base_rate']:.0%}",
            "reasons": [
                {"effect": "helps" if f["direction"] > 0 else "hurts", "fact": claims.get(f["claim_id"], "")}
                for f in report["forecast"]["factors"]
            ],
            "risks": report["key_risks"],
            "items_kept_out": report["counts"]["held"] + report["counts"]["rejected"],
            "what_changed": report["what_changed"],
        }
        language = LANGUAGES[lang]
        for attempt in range(EXPLAIN_ATTEMPTS):
            prompt = agents.explain_prompt(language.prompt, payload, insist=attempt > 0)
            data, usage = await llm.json(f"explainer ({lang})", agents.EXPLAINER_PROVIDER, *prompt)
            usages.append(usage)
            out = {k: enforce(str(data.get(k, "")))[0] for k in ("summary", "what_the_number_means", "watch_out")}
            if language.written_in(" ".join(out.values())):
                break
        else:
            raise LLMError(f"The model kept answering in the wrong language instead of {language.label}; try again.")
        out["disclosure"] = DISCLOSURE
        return out

    async def explain(self, ticker: str, lang: str) -> dict[str, Any]:
        """Plain-language explanation of the stored report in the given language."""
        report = self.results.get(ticker)
        if report is None:
            raise KeyError(f"Run an analysis for {ticker} first.")
        if lang not in report["explanations"]:
            usages: list[Usage] = []
            report["explanations"][lang] = await self._explain(self._require_llm(), report, lang, usages)
            report["usage"] += [u.to_dict() for u in usages]
            report["usage_totals"] = _usage_totals([Usage(**u) for u in report["usage"]])
        return report["explanations"][lang]


@dataclass
class _Run:
    """What one analysis has gathered so far: the evidence, model usage and warnings."""

    stock: Stock
    stats: PriceStats
    pool: list[Document]
    previous: dict[str, Any] | None
    warnings: list[str]
    usages: list[Usage] = field(default_factory=list)

    @property
    def accepted(self) -> list[Document]:
        """Documents that passed screening; only these reach the agents."""
        return [d for d in self.pool if d.verdict == Verdict.ACCEPTED]

    @property
    def docs(self) -> dict[str, Document]:
        """Accepted documents by id, for citation checks."""
        return {d.id: d for d in self.accepted}

    @property
    def new_items(self) -> list[Document]:
        """Live feed items that arrived since the previous analysis."""
        if not self.previous:
            return []
        seen = set(self.previous["evidence_ids"])
        return [d for d in self.pool if d.kind == "feed" and d.id not in seen]

    @property
    def screening_notes(self) -> list[str]:
        """Why each held or rejected document was kept out, for the judge."""
        return [
            f"{d.id}: {d.verdict.value} ({d.flags[-1]})" + (f' titled "{d.title}"' if d.verdict == Verdict.HELD else "")
            for d in self.pool
            if d.verdict != Verdict.ACCEPTED
        ]

    @property
    def change_notes(self) -> list[str]:
        """New feed items and the previous probability, so the judge can say what changed."""
        notes = [
            f"{d.id} ({d.verdict.value}): " + (d.title if d.verdict != Verdict.REJECTED else "content quarantined")
            for d in self.new_items
        ]
        if self.previous:
            notes.append(f"Previous forecast probability: {self.previous['forecast']['probability']:.0%}")
        return notes


def _fingerprint(pool: list[Document]) -> str:
    """Identifies the exact evidence an analysis saw: every document's text and screening verdict."""
    state = [(d.id, d.verdict.value, d.published_at, d.text) for d in pool]
    return hashlib.sha256(json.dumps(state).encode()).hexdigest()


def _age_seconds(report: dict[str, Any]) -> float:
    return (datetime.now(UTC) - datetime.fromisoformat(report["generated_at"])).total_seconds()


def _weigh_live_items(
    factors: dict[str, Factor], claims: dict[str, Claim], docs: dict[str, Document], warnings: list[str]
) -> None:
    """Every accepted live-feed item an analyst cited must count: add its strongest claim if the judge skipped it."""
    weighed = {claims[f.claim_id].doc_id for f in factors.values()}
    for claim in sorted(claims.values(), key=lambda c: -c.strength):
        doc = docs[claim.doc_id]
        if doc.kind != "feed" or doc.id in weighed:
            continue
        direction = 1 if claim.agent == agents.BULL.name else -1  # the bear and the risk analyst argue against
        factors[claim.id] = Factor(
            claim_id=claim.id,
            direction=direction,
            weight=claim.strength,
            trust=doc.trust,
            why="Live feed item the judge did not weigh; counted at the analyst's own strength.",
        )
        weighed.add(doc.id)
        warnings.append(f"Judge skipped live feed item {doc.id}; the desk counted claim {claim.id} for it")


def _factors(
    judge: dict[str, Any], claims: dict[str, Claim], docs: dict[str, Document], warnings: list[str]
) -> list[Factor]:
    """Turn the judge's picks into factors, ignoring any that name an unknown claim or direction."""
    factors: dict[str, Factor] = {}
    for f in judge.get("factors") or []:
        claim = claims.get(str(f.get("claim_id")))
        direction = DIRECTIONS.get(str(f.get("direction", "")).lower())
        if claim is None or direction is None:
            warnings.append(f"Judge factor ignored (unknown claim or direction): {str(f)[:120]}")
            continue
        factors.setdefault(
            claim.id,
            Factor(
                claim_id=claim.id,
                direction=direction,
                weight=_int(f.get("weight"), 1),
                trust=docs[claim.doc_id].trust,
                why=str(f.get("why", ""))[:300],
            ),
        )
    _weigh_live_items(factors, claims, docs, warnings)
    return list(factors.values())


def _report(
    run: _Run, judge: dict[str, Any], forecast: Forecast, claims: list[Claim], rebuttals: list[Claim]
) -> dict[str, Any]:
    """Assemble the stored report. Promissory sentences are removed from everything the judge wrote."""
    previous = run.previous
    thesis, removed = enforce(str(judge.get("thesis", "")))
    what_changed, removed_change = enforce(str(judge.get("what_changed", ""))) if previous else ("", [])
    if previous and not what_changed.strip():  # the judge skipped it; state the facts instead
        what_changed = (
            "New since the last run: "
            + ("; ".join(run.change_notes[:-1]) or "no new feed items")
            + f". The forecast moved from {previous['forecast']['probability']:.0%} "
            f"to {forecast.probability:.0%}."
        )
    pool, stock = run.pool, run.stock
    return {
        "ticker": stock.ticker,
        "symbol": stock.symbol,
        "name": stock.name,
        "sector": stock.sector,
        "generated_at": _now(),
        "price": _stats_dict(run.stats),
        "forecast": forecast.to_dict(),
        "previous_probability": previous["forecast"]["probability"] if previous else None,
        "thesis": thesis,
        "what_changed": what_changed,
        "key_risks": [enforce(str(r))[0] for r in (judge.get("key_risks") or [])][:5],
        "claims": [c.to_dict() for c in claims],
        "rebuttals": [r.to_dict() for r in rebuttals],
        "evidence": [d.to_dict() for d in pool],
        "evidence_ids": [d.id for d in pool],
        "reused": False,
        "counts": {
            "documents": len(pool),
            "accepted": len(run.accepted),
            "held": sum(d.verdict == Verdict.HELD for d in pool),
            "rejected": sum(d.verdict == Verdict.REJECTED for d in pool),
            "claims": len(claims) + len(rebuttals),
            "verified": sum(c.verified for c in claims + rebuttals),
        },
        "guardrail_removed": removed + removed_change,
        "warnings": run.warnings,
        "disclosure": DISCLOSURE,
        "explanations": {},
    }


def _usage_totals(usages: list[Usage]) -> dict[str, Any]:
    return {
        "calls": len(usages),
        "input_tokens": sum(u.input_tokens for u in usages),
        "output_tokens": sum(u.output_tokens for u in usages),
        "fallbacks": sum(u.fallback for u in usages),
        **run_cost(usages),
    }


def _rebuttal(
    rebuttal_id: str, agent: str, raw: dict[str, Any], opposing: list[Claim], docs: dict[str, Document]
) -> Claim:
    """Verify one rebuttal; it must target an opposing claim and say something new."""
    r = verify(_claim(rebuttal_id, agent, raw, stance="rebuttal"), docs)
    r.target_claim_id = raw.get("target_claim_id") if raw.get("target_claim_id") in {c.id for c in opposing} else None
    if r.verified and _words(r.claim) in {_words(c.claim) for c in opposing}:
        r.verified, r.reason = False, "repeats an opposing claim instead of rebutting it"
    return r


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.lower()))


def _int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _claim(claim_id: str, agent: str, raw: dict[str, Any], stance: str) -> Claim:
    return Claim(
        id=claim_id,
        agent=agent,
        claim=str(raw.get("claim", "")).strip(),
        doc_id=str(raw.get("doc_id", "")).strip(),
        quote=str(raw.get("quote", "")).strip(),
        strength=min(max(_int(raw.get("strength"), 1), 1), 3),
        stance=stance,
    )


def _stats_dict(st: PriceStats) -> dict[str, Any]:
    return {
        "last_close": round(st.last_close, 2),
        "last_date": st.last_date,
        "change_1d_pct": round(st.change_1d_pct, 2),
        "return_20d_pct": round(st.return_20d_pct, 2),
        "index_20d_pct": round(st.index_20d_pct, 2),
        "volatility_pct": round(st.volatility_pct, 1),
        "beta": round(st.beta, 2),
        "base_rate_raw": round(st.base_rate.raw, 3),
        "base_rate": round(st.base_rate.shrunk, 3),
        "base_rate_wins": st.base_rate.wins,
        "base_rate_windows": st.base_rate.windows,
        "backtest_forecasts": st.backtest.forecasts,
        "backtest_brier": round(st.backtest.brier, 4),
        "coin_flip_brier": COIN_FLIP_BRIER,
    }
