"""Dates and times as the desk reports them: in India Standard Time, where the NSE trades."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

# India Standard Time has no daylight saving, so a fixed offset is exact all year.
MARKET_TZ = timezone(timedelta(hours=5, minutes=30), "IST")


def market_today() -> date:
    """Return today's date in India, so a forecast made at 1 AM IST is dated that day, not the day before."""
    return datetime.now(MARKET_TZ).date()


def utc_now_iso() -> str:
    """Return the current time in UTC as an ISO 8601 string, to the second."""
    return datetime.now(UTC).isoformat(timespec="seconds")
