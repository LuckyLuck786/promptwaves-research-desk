"""Output guardrails: education, not advice."""

from __future__ import annotations

import re

DISCLOSURE = (
    "Education only, not investment advice. Forecasts are probabilities, not promises: prices can fall "
    "and you can lose money. This is a paper portfolio; no real trades are placed. Talk to a "
    "SEBI-registered investment adviser before investing."
)

PROMISSORY: tuple[re.Pattern[str], ...] = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bguarantee(d|s)?\b",
        r"\brisk[- ]free\b",
        r"\bsure[- ]?shot\b",
        r"\bcan(not|'t| not) (lose|go wrong|fail)\b",
        r"\b(definitely|certainly|surely) (will|going to)\b",
        r"\bassured returns?\b",
        r"\b(you should|you must|we recommend you|i recommend you) (buy|sell|invest)\b",
        r"\b(buy|sell) (it )?now\b",
        r"\bstrong buy\b",
    )
)
SENTENCE = re.compile(r"(?<=[.!?।])\s+")


def enforce(text: str) -> tuple[str, list[str]]:
    """Drop sentences that promise returns or tell the reader to trade. Returns (text, removed)."""
    kept, removed = [], []
    for sentence in SENTENCE.split(text.strip()):
        if any(p.search(sentence) for p in PROMISSORY):
            removed.append(sentence)
        else:
            kept.append(sentence)
    return " ".join(kept), removed
