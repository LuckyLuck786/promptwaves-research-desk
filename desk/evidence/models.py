"""The unit of evidence every claim must trace back to."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum


class Trust(StrEnum):
    DATA = "data"  # computed from exchange price data
    OFFICIAL = "official"  # regulator, exchange or government domain
    MEDIA = "media"  # established financial media
    UNVERIFIED = "unverified"  # social media, unknown sites, no link


class Verdict(StrEnum):
    ACCEPTED = "accepted"  # used in the analysis
    HELD = "held"  # kept out until corroborated
    REJECTED = "rejected"  # manipulation detected; never used


@dataclass
class Document:
    id: str
    ticker: str  # a watchlist ticker or MARKET
    title: str
    text: str
    source_name: str
    url: str | None
    published_at: str | None
    kind: str  # price_stats | profile | results | news | feed
    trust: Trust = Trust.UNVERIFIED
    verdict: Verdict = Verdict.ACCEPTED
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)
