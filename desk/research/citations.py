"""Citation verification: a claim survives only if its quote is really in the cited document.

Every number in the claim must also appear in that quote. Unsourced = hallucination.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass
from difflib import SequenceMatcher

from desk.evidence.models import Document

MIN_QUOTE_CHARS = 12
# Models often join separate passages of one document; each piece must still be verbatim.
QUOTE_PIECES = re.compile(r"\s*(?:\.\.\.|\u2026)\s*|(?<=[.;])\s+(?=[a-z0-9])")
MAX_CLAIM_CHARS = 400
FUZZY_MATCH_RATIO = 0.9
NUMBER_TOLERANCE = 0.051
NUMBER = re.compile(r"(?<![a-z])[-+]?\d+(?:\.\d+)?")
DIGIT_COMMA = re.compile(r"(?<=\d),(?=\d)")
# Phrases from the task framing itself; their numbers are not factual claims.
FRAMING = re.compile(
    r"nifty\s*50|\d+\s*(?:-|\s)?(?:trading[- ])?(?:day|week|month|year)s?\b|\bq[1-4]\b|\bfy\s?\d+", re.IGNORECASE
)
# Models often write non-breaking or typographic hyphens and curly quotes; escaped so they stay visible here.
HYPHENS = "\u2010\u2011\u2012\u2013\u2014\u2212"
QUOTES = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u20b9": "rs "}
TRANSLATE = str.maketrans({**QUOTES, **dict.fromkeys(HYPHENS, "-")})


@dataclass
class Claim:
    """One agent claim with its cited document, quote and verification result."""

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
    match: str = ""  # the passage actually found in the document, for highlighting near-verbatim quotes

    def to_dict(self) -> dict:
        """Return the claim as plain JSON-ready data."""
        return asdict(self)


def normalize(text: str) -> str:
    """Fold case, typographic punctuation, spacing and thousands separators for matching."""
    text = unicodedata.normalize("NFKC", text or "").translate(TRANSLATE).lower()
    text = DIGIT_COMMA.sub("", text)
    return re.sub(r"\s+", " ", text).strip(" .\"'")


def _numbers(text: str) -> list[float]:
    return [abs(float(n)) for n in NUMBER.findall(FRAMING.sub(" ", normalize(text)))]


def _find_quote(quote: str, text: str) -> str | None:
    """Find the matching passage of `text` (both normalized), allowing small copying slips."""
    if quote in text:
        return quote
    m = SequenceMatcher(None, text, quote, autojunk=False).find_longest_match(0, len(text), 0, len(quote))
    return text[m.a : m.a + m.size] if m.size >= FUZZY_MATCH_RATIO * len(quote) else None


def _find_pieces(quote: str, text: str) -> list[str]:
    """Find every checkable piece of a stitched quote, or [] if any piece is not in the text.

    Pieces too short to check are dropped, so numbers in them cannot support the claim.
    """
    pieces = [p.strip(" .;") for p in QUOTE_PIECES.split(quote)]
    pieces = [p for p in pieces if len(p) >= MIN_QUOTE_CHARS]
    found = [match for p in pieces if (match := _find_quote(p, text))]
    return found if len(pieces) > 1 and len(found) == len(pieces) else []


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
    text = normalize(doc.text)
    found = _find_quote(quote, text)
    pieces = [found] if found else _find_pieces(quote, text)
    if not pieces:
        return fail(f"quote not found in {doc.id}")
    claim.match = max(pieces, key=len)
    quoted = _numbers(" ".join(pieces))
    for value in _numbers(claim.claim):
        if not any(abs(value - q) <= NUMBER_TOLERANCE for q in quoted):
            return fail(f"number {value:g} is not in the quoted passage")
    claim.verified, claim.reason = True, "quote and numbers match the source"
    return claim
