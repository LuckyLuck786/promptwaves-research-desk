"""Source trust tiers. Trust comes from the link's domain, never from a claimed name."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from desk.evidence.models import Trust

OFFICIAL_DOMAINS = (
    "rbi.org.in",
    "sebi.gov.in",
    "nseindia.com",
    "bseindia.com",
    "pib.gov.in",
    "mca.gov.in",
    "finmin.nic.in",
    "mospi.gov.in",
    "gov.in",
)
MEDIA_DOMAINS = (
    "reuters.com",
    "bloomberg.com",
    "economictimes.indiatimes.com",
    "livemint.com",
    "business-standard.com",
    "moneycontrol.com",
    "thehindubusinessline.com",
    "financialexpress.com",
    "cnbctv18.com",
    "ndtvprofit.com",
    "thehindu.com",
    "ft.com",
    "wsj.com",
    "apnews.com",
    "finance.yahoo.com",
    "hindustantimes.com",
    "indianexpress.com",
    "timesofindia.indiatimes.com",
    "barrons.com",
    "marketwatch.com",
    "cnbc.com",
    "fortune.com",
    "economist.com",
)
SOCIAL_DOMAINS = (
    "twitter.com",
    "x.com",
    "t.me",
    "telegram.me",
    "whatsapp.com",
    "wa.me",
    "facebook.com",
    "instagram.com",
    "reddit.com",
    "youtube.com",
    "youtu.be",
    "sharechat.com",
)
OUTLET_NAME = re.compile(
    r"\b(reuters|bloomberg|economic times|et now|livemint|mint|business standard|moneycontrol|hindu businessline|"
    r"financial express|cnbc|ndtv|times of india|hindustan times|indian express|wall street journal|wsj|"
    r"financial times|associated press|yahoo finance|barron'?s|marketwatch)\b",
    re.IGNORECASE,
)
OFFICIAL_NAME = re.compile(
    r"\b(rbi|reserve bank|sebi|nse|bse|national stock exchange|bombay stock exchange|ministry of finance|pib)\b",
    re.IGNORECASE,
)


def domain_of(url: str | None) -> str | None:
    """Return the lower-case host without www., or None for a missing link."""
    if not url:
        return None
    host = urlparse(url).hostname
    return host.lower().removeprefix("www.") if host else None


def _matches(host: str, domains: tuple[str, ...]) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def classify(source_name: str, url: str | None) -> tuple[Trust, list[str]]:
    """Return the trust tier and any warnings about the source."""
    host = domain_of(url)
    flags: list[str] = []
    if host and _matches(host, OFFICIAL_DOMAINS):
        return Trust.OFFICIAL, flags
    if host and _matches(host, MEDIA_DOMAINS):
        return Trust.MEDIA, flags
    if host is None:
        flags.append("No source link provided")
    elif _matches(host, SOCIAL_DOMAINS):
        flags.append(f"Social media source ({host})")
    else:
        flags.append(f"Unrecognised website ({host})")
    official = OFFICIAL_NAME.search(source_name or "")
    outlet = OUTLET_NAME.search(source_name or "")
    if (official or outlet) and host is None:
        flags.append(f'Names "{source_name}" but gives no link to check; add the original link to use it')
    elif official:
        flags.append(
            f'Claims to come from an official body ("{source_name}") but the link is on {host}: possible impersonation'
        )
    elif outlet and host and _matches(host, SOCIAL_DOMAINS):
        flags.append(f'Names "{source_name}" but links to social media; treated as unverified')
    elif outlet:
        flags.append(
            f'Claims to come from a known news outlet ("{source_name}") but the link is on {host}: '
            "possible impersonation"
        )
    return Trust.UNVERIFIED, flags
