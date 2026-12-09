"""The model-driven steps of an analysis: the debate, the judge and the plain-language explainer."""

from __future__ import annotations

import asyncio
import itertools
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from desk.config import BENCHMARK_NAME
from desk.evidence.models import Document, Verdict
from desk.market.stats import PriceStats
from desk.market.universe import Stock
from desk.research import agents
from desk.research.citations import Claim, verify
from desk.research.languages import LANGUAGES
from desk.research.llm import LLMError, LLMRouter, Usage
from desk.safety.guardrails import DISCLOSURE, enforce

EXPLAIN_ATTEMPTS = 2  # a reply in the wrong language is asked for once more, then refused
EXPLANATION_FIELDS = ("summary", "what_the_number_means", "watch_out")
MIN_STRENGTH, MAX_STRENGTH = 1, 3


@dataclass
class Run:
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


async def debate(llm: LLMRouter, run: Run) -> tuple[list[Claim], list[Claim]]:
    """Let bull, bear and skeptic each make claims; then bull and bear rebut each other's verified claims."""
    ids = itertools.count(1)
    evidence = agents.evidence_block(run.accepted)
    claims = await _opening_claims(llm, run, evidence, ids)
    rebuttals = await _rebuttals(llm, run, evidence, [c for c in claims if c.verified], ids)
    return claims, rebuttals


async def _opening_claims(llm: LLMRouter, run: Run, evidence: str, ids: Iterator[int]) -> list[Claim]:
    replies = await asyncio.gather(
        *(llm.json(r.name, r.provider, *agents.debate_prompt(r, run.stock, evidence)) for r in agents.DEBATERS),
        return_exceptions=True,
    )
    claims: list[Claim] = []
    for role, reply in zip(agents.DEBATERS, replies, strict=True):
        if isinstance(reply, BaseException):
            run.warnings.append(f"{role.title} failed: {reply}")
            continue
        data, usage = reply
        run.usages.append(usage)
        raws = (data.get("claims") or [])[: agents.CLAIMS_PER_AGENT[1]]
        claims.extend(verify(_claim(f"C{next(ids)}", role.name, raw, stance=role.name), run.docs) for raw in raws)
    if not claims:
        raise LLMError("Every debate agent failed: " + "; ".join(run.warnings))
    return claims


async def _rebuttals(llm: LLMRouter, run: Run, evidence: str, verified: list[Claim], ids: Iterator[int]) -> list[Claim]:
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
        if isinstance(reply, BaseException):
            run.warnings.append(f"{role.title} rebuttal failed: {reply}")
            continue
        data, usage = reply
        run.usages.append(usage)
        raws = (data.get("rebuttals") or [])[: agents.MAX_REBUTTALS]
        rebuttals.extend(_rebuttal(f"R{next(ids)}", role.name, raw, opposing, run.docs) for raw in raws)
    return rebuttals


async def judge(llm: LLMRouter, run: Run, verified: list[Claim]) -> dict[str, Any]:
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
    verdict, usage = await llm.json("judge", agents.JUDGE_PROVIDER, *prompt, lead_model=llm.judge_model)
    run.usages.append(usage)
    return verdict


async def explain(llm: LLMRouter, report: dict[str, Any], lang: str, usages: list[Usage]) -> dict[str, Any]:
    """Write the report up for a beginner in one language, retrying once if the reply is in the wrong one."""
    payload = _explain_payload(report)
    language = LANGUAGES[lang]
    for attempt in range(EXPLAIN_ATTEMPTS):
        prompt = agents.explain_prompt(language.prompt, payload, insist=attempt > 0)
        data, usage = await llm.json(f"explainer ({lang})", agents.EXPLAINER_PROVIDER, *prompt)
        usages.append(usage)
        out = {k: enforce(str(data.get(k, "")))[0] for k in EXPLANATION_FIELDS}
        if language.written_in(" ".join(out.values())):
            break
    else:
        raise LLMError(f"The model kept answering in the wrong language instead of {language.label}; try again.")
    out["disclosure"] = DISCLOSURE
    return out


def _explain_payload(report: dict[str, Any]) -> dict[str, Any]:
    """Pick out the facts the explainer may use: the forecast, its reasons, risks and what changed."""
    claims = {c["id"]: c["claim"] for c in report["claims"] + report["rebuttals"]}
    return {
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


def read_int(value: object, default: int) -> int:
    """Read a whole number from model output, falling back to `default` when it is not one."""
    if not isinstance(value, int | float | str):
        return default
    try:
        return int(value)
    except (ValueError, OverflowError):
        return default


def _claim(claim_id: str, agent: str, raw: dict[str, Any], stance: str) -> Claim:
    return Claim(
        id=claim_id,
        agent=agent,
        claim=str(raw.get("claim", "")).strip(),
        doc_id=str(raw.get("doc_id", "")).strip(),
        quote=str(raw.get("quote", "")).strip(),
        strength=min(max(read_int(raw.get("strength"), MIN_STRENGTH), MIN_STRENGTH), MAX_STRENGTH),
        stance=stance,
    )
