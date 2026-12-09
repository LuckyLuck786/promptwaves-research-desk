"""Turning a finished debate into the stored report: the judge's factors, counts, price facts and usage."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from desk.clock import utc_now_iso
from desk.evidence.models import Document, Verdict
from desk.market.stats import COIN_FLIP_BRIER, PriceStats
from desk.research import agents
from desk.research.citations import Claim
from desk.research.cost import run_cost
from desk.research.debate import Run, read_int
from desk.research.forecast import Factor, Forecast
from desk.research.llm import Usage
from desk.safety.guardrails import DISCLOSURE, enforce

DIRECTIONS = {"up": 1, "down": -1}
MAX_KEY_RISKS = 5
MAX_WHY_CHARS = 300
MAX_LOGGED_FACTOR_CHARS = 120


def fingerprint(pool: list[Document]) -> str:
    """Identify the exact evidence an analysis saw: every document's text and screening verdict."""
    state = [(d.id, d.verdict.value, d.published_at, d.text) for d in pool]
    return hashlib.sha256(json.dumps(state).encode()).hexdigest()


def age_seconds(report: dict[str, Any]) -> float:
    """Return how many seconds ago the report was made."""
    return (datetime.now(UTC) - datetime.fromisoformat(report["generated_at"])).total_seconds()


def factors_from_judge(
    verdict: dict[str, Any], claims: dict[str, Claim], docs: dict[str, Document], warnings: list[str]
) -> list[Factor]:
    """Turn the judge's picks into factors, ignoring any that name an unknown claim or direction."""
    factors: dict[str, Factor] = {}
    for f in verdict.get("factors") or []:
        claim = claims.get(str(f.get("claim_id")))
        direction = DIRECTIONS.get(str(f.get("direction", "")).lower())
        if claim is None or direction is None:
            warnings.append(f"Judge factor ignored (unknown claim or direction): {str(f)[:MAX_LOGGED_FACTOR_CHARS]}")
            continue
        factors.setdefault(
            claim.id,
            Factor(
                claim_id=claim.id,
                direction=direction,
                weight=read_int(f.get("weight"), 1),
                trust=docs[claim.doc_id].trust,
                why=str(f.get("why", ""))[:MAX_WHY_CHARS],
            ),
        )
    _weigh_live_items(factors, claims, docs, warnings)
    return list(factors.values())


def _weigh_live_items(
    factors: dict[str, Factor], claims: dict[str, Claim], docs: dict[str, Document], warnings: list[str]
) -> None:
    """Make every accepted live-feed item an analyst cited count: add its strongest claim if the judge skipped it."""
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


def build_report(
    run: Run, verdict: dict[str, Any], forecast: Forecast, claims: list[Claim], rebuttals: list[Claim]
) -> dict[str, Any]:
    """Assemble the stored report. Promissory sentences are removed from everything the judge wrote."""
    previous = run.previous
    thesis, removed = enforce(str(verdict.get("thesis", "")))
    what_changed, removed_change = enforce(str(verdict.get("what_changed", ""))) if previous else ("", [])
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
        "generated_at": utc_now_iso(),
        "price": stats_dict(run.stats),
        "forecast": forecast.to_dict(),
        "previous_probability": previous["forecast"]["probability"] if previous else None,
        "thesis": thesis,
        "what_changed": what_changed,
        "key_risks": [enforce(str(r))[0] for r in (verdict.get("key_risks") or [])][:MAX_KEY_RISKS],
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


def usage_totals(usages: list[Usage]) -> dict[str, Any]:
    """Add up calls, tokens, fallbacks and list-price cost for a run."""
    return {
        "calls": len(usages),
        "input_tokens": sum(u.input_tokens for u in usages),
        "output_tokens": sum(u.output_tokens for u in usages),
        "fallbacks": sum(u.fallback for u in usages),
        **run_cost(usages),
    }


def stats_dict(st: PriceStats) -> dict[str, Any]:
    """Return the price facts shown with a stock, rounded for display."""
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
