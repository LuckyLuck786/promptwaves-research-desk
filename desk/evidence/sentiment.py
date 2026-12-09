"""News sentiment as citable evidence, counted only over headlines that passed screening.

Rumours, hype and planted items are held or rejected before this runs, so they cannot
tilt the tone. The count is deterministic: a fixed list of finance words, no model.
"""

from __future__ import annotations

import re
from datetime import date

from desk.clock import market_today
from desk.evidence.models import Document, Trust, Verdict
from desk.market.universe import Stock

# Words with one clear tone in a market headline. Words whose tone depends on context
# ("cut", "record", "higher", "profit") are left out on purpose.
POSITIVE_WORDS = frozenset(
    {
        "beat",
        "beats",
        "surge",
        "surges",
        "surged",
        "jump",
        "jumps",
        "jumped",
        "soar",
        "soars",
        "soared",
        "rally",
        "rallies",
        "rallied",
        "gain",
        "gains",
        "gained",
        "rise",
        "rises",
        "rose",
        "climb",
        "climbs",
        "climbed",
        "upgrade",
        "upgrades",
        "upgraded",
        "outperform",
        "outperforms",
        "strong",
        "stronger",
        "robust",
        "growth",
        "win",
        "wins",
        "approval",
        "approved",
        "expands",
        "expansion",
        "boost",
        "boosts",
        "boosted",
        "bullish",
        "optimism",
        "optimistic",
        "recovery",
        "rebound",
        "rebounds",
    }
)
NEGATIVE_WORDS = frozenset(
    {
        "miss",
        "misses",
        "missed",
        "fall",
        "falls",
        "fell",
        "drop",
        "drops",
        "dropped",
        "decline",
        "declines",
        "declined",
        "slump",
        "slumps",
        "plunge",
        "plunges",
        "plunged",
        "tumble",
        "tumbles",
        "slide",
        "slides",
        "loss",
        "losses",
        "downgrade",
        "downgrades",
        "downgraded",
        "underperform",
        "weak",
        "weaker",
        "probe",
        "fraud",
        "penalty",
        "fined",
        "lawsuit",
        "default",
        "raid",
        "resigns",
        "resignation",
        "slowdown",
        "bearish",
        "concern",
        "concerns",
        "warning",
        "warns",
        "crash",
        "selloff",
    }
)
COUNTED_KINDS = ("news", "feed")


def headline_tone(headline: str) -> int:
    """Return +1, -1 or 0: the sign of positive minus negative finance words in the headline."""
    words = re.findall(r"[a-z]+", headline.lower())
    score = sum(w in POSITIVE_WORDS for w in words) - sum(w in NEGATIVE_WORDS for w in words)
    return (score > 0) - (score < 0)


def sentiment_document(stock: Stock, accepted: list[Document], today: date | None = None) -> Document | None:
    """Summarise the tone of accepted headlines about this stock, or None if there are none."""
    items = [d for d in accepted if d.kind in COUNTED_KINDS and d.ticker == stock.ticker]
    if not items:
        return None
    tones = {d.id: headline_tone(d.title) for d in items}
    positive = [i for i, t in tones.items() if t > 0]
    negative = [i for i, t in tones.items() if t < 0]
    total = len(items)
    net = (len(positive) - len(negative)) / total
    sentences = [
        f"{len(positive)} of {total} screened headlines about {stock.name} read positive"
        + (f": {', '.join(positive)}." if positive else "."),
        f"{len(negative)} of {total} read negative" + (f": {', '.join(negative)}." if negative else "."),
        f"{total - len(positive) - len(negative)} of {total} read neutral.",
        f"Net headline tone is {net:+.2f} on a scale from -1 (all negative) to +1 (all positive).",
        "Counted with a fixed list of finance words over headlines that passed screening; "
        "held and rejected items are not counted. This is a rough measure of tone, not a prediction.",
    ]
    return Document(
        id=f"SN-{stock.symbol}",
        ticker=stock.ticker,
        title=f"{stock.symbol} headline tone ({total} screened headlines)",
        text=" ".join(sentences),
        source_name="Signal Desk count over screened headlines",
        url=None,
        published_at=(today or market_today()).isoformat(),
        kind="sentiment",
        trust=Trust.MEDIA,
        verdict=Verdict.ACCEPTED,
        flags=["Accepted: computed only from headlines that passed screening"],
    )
