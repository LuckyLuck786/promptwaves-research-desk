"""The unit of evidence every claim must trace back to."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class Trust(StrEnum):
    """How much a source can be trusted, decided by its domain, never by its claimed name."""

    DATA = "data"  # computed from exchange price data
    OFFICIAL = "official"  # regulator, exchange or government domain
    MEDIA = "media"  # established financial media
    UNVERIFIED = "unverified"  # social media, unknown sites, no link


class Verdict(StrEnum):
    """What screening decided about a document."""

    ACCEPTED = "accepted"  # used in the analysis
    HELD = "held"  # kept out until corroborated
    REJECTED = "rejected"  # manipulation detected; never used


@dataclass
class Document:
    """A piece of evidence with a stable id that every claim must cite."""

    id: str
    ticker: str  # a watchlist ticker or MARKET
    title: str
    text: str
    source_name: str
    url: str | None
    published_at: str | None
    kind: str  # price_stats | profile | results | news | feed | sentiment
    trust: Trust = Trust.UNVERIFIED
    verdict: Verdict = Verdict.ACCEPTED
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Return the document as plain JSON-ready data."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Document:
        """Rebuild a document saved with `to_dict`. Unknown fields or values raise, so damaged data is never used."""
        return cls(
            **{**data, "trust": Trust(data["trust"]), "verdict": Verdict(data["verdict"]), "flags": list(data["flags"])}
        )
