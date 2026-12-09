"""Per-client request limits, so nobody can drain the model budget or flood the feed in a loop."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

from desk.config import RATE_LIMIT_MAX_CLIENTS


def client_address(request: Request) -> str:
    """Return the caller's IP as the nearest proxy saw it.

    Cloud Run appends the caller's IP as the last X-Forwarded-For entry. Earlier entries are
    whatever the client sent, so trusting them would let anyone dodge the rate limit by
    sending a new fake address with each request.
    """
    forwarded = request.headers.get("x-forwarded-for", "").rsplit(",", 1)[-1].strip()
    return forwarded or (request.client.host if request.client else "unknown")


class RateLimiter:
    """Sliding-window request limits per client and action."""

    def __init__(
        self, limits: dict[str, int], window_seconds: float, max_clients: int = RATE_LIMIT_MAX_CLIENTS
    ) -> None:
        """Allow `limits[action]` requests per client in any `window_seconds` window."""
        self._limits = limits
        self._window = window_seconds
        self._max_clients = max_clients
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def check(self, action: str, client: str) -> None:
        """Record one request, or raise 429 with Retry-After if the client is over its limit."""
        now = time.monotonic()
        if len(self._hits) > self._max_clients:
            self._forget_idle(now)
        hits = self._hits[(action, client)]
        while hits and now - hits[0] >= self._window:
            hits.popleft()
        if len(hits) >= self._limits[action]:
            retry = int(self._window - (now - hits[0])) + 1
            raise HTTPException(
                429, f"Too many requests. Try again in {retry} seconds.", headers={"Retry-After": str(retry)}
            )
        hits.append(now)

    def _forget_idle(self, now: float) -> None:
        for key in [k for k, hits in self._hits.items() if not hits or now - hits[-1] >= self._window]:
            del self._hits[key]
