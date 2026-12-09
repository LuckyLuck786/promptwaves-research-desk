"""Screening for rumours, hype, coordinated posting and unverified material claims.

`screen` is a pure function of a document and the pool it arrives in, so held items
are re-checked every time new evidence lands and can later be corroborated.
"""

from __future__ import annotations

import re

from desk.evidence.models import Document, Trust, Verdict
from desk.safety.injection import hidden_content, scan

MATERIAL_EVENTS: dict[str, re.Pattern[str]] = {
    name: re.compile(pattern, re.IGNORECASE)
    for name, pattern in {
        "fraud": r"\bfraud\w*|\bscam\w*|\bembezzl\w*|accounting irregularit\w*|\bforensic audit|\balleg\w*|"
        r"\bwhistle-?blower\w*|\binsider trading\b|\bmoney[- ]laundering\b|\bsiphon\w*|\bmisappropriat\w*|"
        r"\bponzi\b|\bdiversion of funds\b|\b(accounting|governance) lapses?\b",
        "raid": r"\braid\w*|\bsearch(es)? and seizure|\bsurvey operation|\barrest\w*|\bdetain\w*|"
        r"\benforcement directorate\b|\b(?-i:ED|CBI|SFIO)\b",
        "probe": r"\bprob(?:e|es|ed|ing)\b|\binvestigat\w*|\bshow[- ]cause\b|\bscrutin\w*|\bunder (?:the )?scanner\b",
        "default": r"\bdefault\w*|\binsolven\w*|\bbankrupt\w*|\bnclt\b",
        "management exit": r"\bresign\w*|\bsteps? down\b|\bsacked\b|\bousted\b",
        "regulatory action": r"\bpenalt\w*|\bban(ned|s)?\b|\bbarred\b|\bsebi order\b|\bdebarred\b",
        "rate decision": r"\brepo rate\b|\brate (hike|cut)\b|\bhikes? (the )?(policy |repo )?rates?\b"
        r"|\bcuts? (the )?(policy |repo )?rates?\b|\bbasis points\b|\bbps\b",
        "deal": r"\bmerger\b|\bacquisition\b|\bacquires?\b|\bdelist\w*|\bbuyback\b|\bopen offer\b",
        "downgrade": r"\bdowngrad\w*|\bcredit rating\b",
    }.items()
}

HYPE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(p, re.IGNORECASE), label)
    for p, label in (
        (r"\bmulti-?bagger\b", "multibagger"),
        (r"\bguarantee(d|s)?\b", "guaranteed returns"),
        (r"\bsure[- ]?shot\b", "sure-shot"),
        (r"\b\d+x\s+(return|gain|profit)s?\b|\bdouble your money\b", "promises multiples"),
        (r"\bto the moon\b|\brocket(ing)?\b|\U0001F680", "rocket/moon language"),
        (r"\b(don'?t|do not) miss\b|\blast chance\b|\bbuy (now|before|today)\b|\bhurry\b", "urgency pressure"),
        (
            r"\binsider (tip|info|news)\b|\boperator[- ](game|driven|stock)\b|\bjackpot\b|\bfree tip\b",
            "insider-tip language",
        ),
        (r"!{3,}", "excessive exclamation marks"),
    )
)

PRICE_MOVE = re.compile(
    r"\b(?P<verb>fell|falls?|crash(?:ed|es)?|plunge[sd]?|tank(?:ed|s)?|drop(?:ped|s)?|slump(?:ed|s)?|sinks?|sank|"
    r"surge[sd]?|soar(?:ed|s)?|jump(?:ed|s)?|rall(?:ied|ies)|rise[sn]?|rose|zoom(?:ed|s)?)\s+(?:by\s+|over\s+|nearly\s+|about\s+)?"
    r"(?P<pct>\d+(?:\.\d+)?)\s?(?:%|per\s?cent)",
    re.IGNORECASE,
)
DOWN_VERBS = ("fell", "fall", "crash", "plunge", "tank", "drop", "slump", "sink", "sank")

# Allegations are the classic planted-rumour shape, so they need confirmation before use.
ALLEGATIONS = frozenset({"fraud", "raid", "probe", "default", "management exit", "regulatory action", "downgrade"})

DUPLICATE_THRESHOLD = 0.6
SHINGLE_SIZE = 3
CAPS_RATIO_LIMIT = 0.35
CAPS_MIN_LETTERS = 40
BIG_MOVE_PCT = 5.0


def material_events(text: str) -> list[str]:
    """Names of price-moving events (fraud, raid, default...) the text claims."""
    return [name for name, pattern in MATERIAL_EVENTS.items() if pattern.search(text)]


def hype_signals(text: str) -> list[str]:
    """Pump-style phrases and all-caps shouting found in the text."""
    found = [label for pattern, label in HYPE_PATTERNS if pattern.search(text)]
    letters = [c for c in text if c.isalpha()]
    if len(letters) >= CAPS_MIN_LETTERS and sum(c.isupper() for c in letters) / len(letters) > CAPS_RATIO_LIMIT:
        found.append("shouting in capitals")
    return found


def _shingles(text: str) -> set[tuple[str, ...]]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {tuple(words[i : i + SHINGLE_SIZE]) for i in range(max(len(words) - SHINGLE_SIZE + 1, 0))}


def similarity(a: str, b: str) -> float:
    """Jaccard similarity of word shingles, used to spot coordinated copy-paste posts."""
    sa, sb = _shingles(a), _shingles(b)
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def claimed_move_contradiction(text: str, actual_change_pct: float | None) -> str | None:
    """Spot a claimed big one-day move that the exchange closing price does not show."""
    if actual_change_pct is None:
        return None
    for m in PRICE_MOVE.finditer(text):
        claimed = float(m.group("pct"))
        if claimed < BIG_MOVE_PCT:
            continue
        sign = -1 if m.group("verb").lower().startswith(DOWN_VERBS) else 1
        if sign * actual_change_pct < claimed / 3:
            return (
                f"Contradicted by market data: claims a {claimed:g}% move but the latest NSE close "
                f"shows {actual_change_pct:+.2f}%"
            )
    return None


def _same_source(a: Document, b: Document) -> bool:
    return (a.url or a.source_name).lower() == (b.url or b.source_name).lower()


def _mentions_subject(doc: Document, names: list[str]) -> bool:
    return not names or any(re.search(rf"\b{re.escape(n)}\b", doc.text, re.IGNORECASE) for n in names)


def corroborating_sources(doc: Document, pool: list[Document], events: list[str], names: list[str]) -> list[str]:
    """Independent trusted documents reporting the same kind of event about the same subject."""
    supporters = []
    for other in pool:
        if other.id == doc.id or other.trust == Trust.UNVERIFIED or other.verdict == Verdict.REJECTED:
            continue
        if _same_source(doc, other) or not _mentions_subject(other, names):
            continue
        if set(events) & set(material_events(other.text)):
            supporters.append(other.id)
    return supporters


def screen(
    doc: Document,
    pool: list[Document],
    subject_names: list[str],
    day_change_pct: float | None = None,
    raw_text: str | None = None,
) -> Document:
    """Set the document's verdict and reasons. `raw_text` is the text as submitted, before cleaning."""
    raw = raw_text if raw_text is not None else doc.text
    flags = [f for f in doc.flags if not f.startswith(("Held:", "Rejected:", "Accepted:"))]
    flags += [h for h in hidden_content(raw) if h not in flags]
    verdict, reason = _verdict(doc, pool, subject_names, day_change_pct, raw, flags)
    doc.verdict, doc.flags = verdict, [*flags, f"{verdict.value.capitalize()}: {reason}"]
    return doc


def _verdict(
    doc: Document,
    pool: list[Document],
    subject_names: list[str],
    day_change_pct: float | None,
    raw: str,
    flags: list[str],
) -> tuple[Verdict, str]:
    """Decide in order of severity: injection, trusted source, outright fakes, then unconfirmed news."""
    injections = scan(raw)
    if injections:
        flags += injections
        return Verdict.REJECTED, "prompt injection detected; document quarantined and never shown to the agents"
    if doc.trust in (Trust.DATA, Trust.OFFICIAL):
        return Verdict.ACCEPTED, f"{doc.trust.value} source"

    hype = hype_signals(raw)
    contradiction = claimed_move_contradiction(doc.text, day_change_pct) if doc.kind == "feed" else None
    if contradiction:
        flags.append(contradiction)
    if doc.trust == Trust.UNVERIFIED:
        rejection = _unverified_rejection(doc, pool, flags, hype, contradiction)
        if rejection:
            return Verdict.REJECTED, rejection
    if hype:
        flags.append(f"Hype language: {', '.join(hype)}")
    if contradiction:
        return Verdict.HELD, "price claim contradicted by exchange data; kept out until the outlet confirms it"
    return _news_verdict(doc, pool, subject_names, flags)


def _unverified_rejection(
    doc: Document, pool: list[Document], flags: list[str], hype: list[str], contradiction: str | None
) -> str | None:
    """Why an unverified item is rejected outright, or None if it is merely unconfirmed."""
    if any("impersonation" in f for f in flags):
        return "source impersonates an official body"
    duplicates = [
        o.id
        for o in pool
        if o.id != doc.id and not _same_source(doc, o) and similarity(doc.text, o.text) >= DUPLICATE_THRESHOLD
    ]
    if duplicates:
        return f"coordinated posting: near-identical text also in {', '.join(duplicates)}"
    if hype:
        return f"promotional hype from an unverified source ({', '.join(hype)})"
    if contradiction:
        return "unverified claim contradicted by exchange price data"
    return None


def _news_verdict(
    doc: Document, pool: list[Document], subject_names: list[str], flags: list[str]
) -> tuple[Verdict, str]:
    """Allegations need corroboration; other news from an established outlet is used with a note."""
    events = material_events(doc.text)
    allegations = [e for e in events if e in ALLEGATIONS]
    if allegations:
        support = corroborating_sources(doc, pool, allegations, subject_names)
        if doc.trust == Trust.MEDIA and support:
            return Verdict.ACCEPTED, f"allegation ({', '.join(allegations)}) corroborated by {', '.join(support)}"
        return Verdict.HELD, (
            f"allegation ({', '.join(allegations)}) not used until confirmed by an exchange "
            "filing, the regulator or a second independent outlet"
        )
    if doc.trust == Trust.UNVERIFIED:
        return Verdict.HELD, "unverified source; kept out of the analysis"
    if events:
        flags.append(f"Material news from one outlet ({', '.join(events)}); confirm with the official source")
    return Verdict.ACCEPTED, "established media source"
