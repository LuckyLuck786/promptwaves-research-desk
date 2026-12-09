"""Citation verification. A claim survives only if its quote is really in the cited
document and every number in the claim appears in that quote. Unsourced = hallucination."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher

from desk.evidence.models import Document

MIN_QUOTE_CHARS = 12
MAX_CLAIM_CHARS = 400
FUZZY_MATCH_RATIO = 0.9
NUMBER_TOLERANCE = 0.051
NUMBER = re.compile(r"(?<![a-z])[-+]?\d+(?:\.\d+)?")
DIGIT_COMMA = re.compile(r"(?<=\d),(?=\d)")
# Phrases from the task framing itself; their numbers are not factual claims.
FRAMING = re.compile(r"nifty\s*50|\d+\s*(?:-|\s)?(?:trading[- ])?(?:day|week|month|year)s?\b|\bq[1-4]\b|\bfy\s?\d+", re.IGNORECASE)
HYPHENS = "‐‑‒–—−"  # models often write non-breaking or typographic hyphens
TRANSLATE = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "₹": "rs ",
                           **{h: "-" for h in HYPHENS}})


@dataclass
class Claim:
    id: str
    agent: str
    claim: str
    doc_id: str
    quote: str
    strength: int
    stance: str
    verified: bool = False
    reason: str = ""
    target_claim_id: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").translate(TRANSLATE).lower()
    text = DIGIT_COMMA.sub("", text)
    return re.sub(r"\s+", " ", text).strip(" .\"'")


def _numbers(text: str) -> list[float]:
    return [abs(float(n)) for n in NUMBER.findall(FRAMING.sub(" ", normalize(text)))]


def _quote_in_text(quote: str, text: str) -> bool:
    if quote in text:
        return True
    match = SequenceMatcher(None, text, quote, autojunk=False).find_longest_match(0, len(text), 0, len(quote))
    return match.size >= FUZZY_MATCH_RATIO * len(quote)


def verify(claim: Claim, docs: dict[str, Document]) -> Claim:
    """Mark the claim verified or explain why it was discarded."""

    def fail(reason: str) -> Claim:
        claim.verified, claim.reason = False, reason
        return claim

    if not claim.claim or len(claim.claim) > MAX_CLAIM_CHARS:
        return fail("empty or overlong claim")
    doc = docs.get(claim.doc_id)
    if doc is None:
        return fail(f"cites {claim.doc_id!r}, which is not in the accepted evidence")
    quote = normalize(claim.quote)
    if len(quote) < MIN_QUOTE_CHARS:
        return fail("quote too short to check")
    if not _quote_in_text(quote, normalize(doc.text)):
        return fail(f"quote not found in {doc.id}")
    quoted = _numbers(claim.quote)
    for value in _numbers(claim.claim):
        if not any(abs(value - q) <= NUMBER_TOLERANCE for q in quoted):
            return fail(f"number {value:g} is not in the quoted passage")
    claim.verified, claim.reason = True, "quote and numbers match the source"
    return claim
