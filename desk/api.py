"""HTTP API and static web UI."""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from desk.config import (
    BENCHMARK_TICKER,
    FEED_BODY_MAX,
    FEED_SOURCE_MAX,
    FEED_TITLE_MAX,
    FEED_URL_MAX,
    MAX_DRAWDOWN_LIMIT,
    MAX_POSITION_WEIGHT,
    MAX_REQUEST_BYTES,
    MAX_SECTOR_WEIGHT,
    MIN_CASH_WEIGHT,
    RATE_LIMIT_MAX_CLIENTS,
    RATE_LIMIT_WINDOW_SECONDS,
    RATE_LIMITS,
    load_settings,
)
from desk.market.prices import SOURCE_NAME, MarketDataError, YahooMarket
from desk.market.stats import base_rate
from desk.market.universe import BY_TICKER, MARKET_WIDE, WATCHLIST
from desk.portfolio.risk import build_portfolio
from desk.research.llm import LLMError, LLMRouter
from desk.research.pipeline import LANGUAGES, Desk, FeedFullError
from desk.safety.guardrails import DISCLOSURE

WEB_DIR = Path(__file__).parent / "web"
MAX_CONCURRENT_ANALYSES = 2
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
                               "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Cross-Origin-Opener-Policy": "same-origin",
}


def client_address(request: Request) -> str:
    """Return the caller's IP as the nearest proxy saw it.

    Cloud Run appends the caller's IP as the last X-Forwarded-For entry. Earlier entries are
    whatever the client sent, so trusting them would let anyone dodge the rate limit by
    sending a new fake address with each request.
    """
    forwarded = request.headers.get("x-forwarded-for", "").rsplit(",", 1)[-1].strip()
    return forwarded or (request.client.host if request.client else "unknown")


class RateLimiter:
    """Sliding-window request limits per client, so nobody can drain the model budget in a loop."""

    def __init__(self, limits: dict[str, int], window_seconds: float,
                 max_clients: int = RATE_LIMIT_MAX_CLIENTS) -> None:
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
            raise HTTPException(429, f"Too many requests. Try again in {retry} seconds.",
                                headers={"Retry-After": str(retry)})
        hits.append(now)

    def _forget_idle(self, now: float) -> None:
        for key in [k for k, hits in self._hits.items() if not hits or now - hits[-1] >= self._window]:
            del self._hits[key]


class FeedItemIn(BaseModel):
    """A live feed item as submitted. Every field is validated here, at the boundary."""
    title: str = Field(min_length=3, max_length=FEED_TITLE_MAX)
    body: str = Field(default="", max_length=FEED_BODY_MAX)
    source_name: str = Field(min_length=1, max_length=FEED_SOURCE_MAX)
    url: str | None = Field(default=None, max_length=FEED_URL_MAX)
    ticker: str = MARKET_WIDE

    @field_validator("url")
    @classmethod
    def _url(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if not v:
            return None
        parsed = urlparse(v)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise ValueError("Source link must be a full http(s) URL")
        return v

    @field_validator("ticker")
    @classmethod
    def _ticker(cls, v: str) -> str:
        if v != MARKET_WIDE and v not in BY_TICKER:
            raise ValueError(f"Unknown ticker {v}")
        return v


def create_app(desk: Desk | None = None, limits: dict[str, int] | None = None) -> FastAPI:
    """Build the FastAPI app. Tests pass a desk with fakes and tighter rate limits."""
    desk = desk or Desk(YahooMarket(), LLMRouter(load_settings()))
    app = FastAPI(title="Signal Desk", description="Multi-agent AI research desk for Indian stocks. Education only.")
    analyses = asyncio.Semaphore(MAX_CONCURRENT_ANALYSES)
    limiter = RateLimiter(limits or RATE_LIMITS, RATE_LIMIT_WINDOW_SECONDS)

    def limited(action: str):
        async def check(request: Request) -> None:
            limiter.check(action, client_address(request))
        return Depends(check)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > MAX_REQUEST_BYTES:
            response = JSONResponse(status_code=413, content={"detail": "Request body is too large"})
        else:
            response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    @app.exception_handler(MarketDataError)
    async def _market(_: Request, exc: MarketDataError):
        return JSONResponse(status_code=503, content={"detail": f"Market data unavailable: {exc}"})

    @app.exception_handler(LLMError)
    async def _llm(_: Request, exc: LLMError):
        return JSONResponse(status_code=502, content={"detail": f"Model call failed: {exc}"})

    @app.exception_handler(FeedFullError)
    async def _full(_: Request, exc: FeedFullError):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    def _known(ticker: str) -> str:
        if ticker not in BY_TICKER:
            raise HTTPException(404, f"{ticker} is not on the watchlist")
        return ticker

    @app.get("/api/health")
    async def health():
        return {"ok": True}

    @app.get("/api/about")
    async def about():
        return {
            "data_source": SOURCE_NAME, "benchmark": BENCHMARK_TICKER,
            "models": desk.llm.describe() if desk.llm else {},
            "limits": {"max_position": MAX_POSITION_WEIGHT, "max_sector": MAX_SECTOR_WEIGHT,
                       "min_cash": MIN_CASH_WEIGHT, "max_drawdown": MAX_DRAWDOWN_LIMIT},
            "disclosure": DISCLOSURE,
        }

    @app.get("/api/watchlist")
    async def watchlist():
        return await desk.watchlist()

    @app.get("/api/feed")
    async def feed():
        return await desk.screened_feed()

    @app.post("/api/feed", status_code=201, dependencies=[limited("feed")])
    async def add_feed(item: FeedItemIn):
        doc = await desk.add_feed_item(item.title, item.body, item.source_name, item.url, item.ticker)
        return doc.to_dict()

    @app.post("/api/analyze/{ticker}", dependencies=[limited("analyze")])
    async def analyze(ticker: str):
        async with analyses:
            return await desk.analyze(_known(ticker))

    @app.get("/api/report/{ticker}")
    async def report(ticker: str):
        found = desk.results.get(_known(ticker))
        if found is None:
            raise HTTPException(404, "No analysis yet for this stock")
        return found

    @app.get("/api/explain/{ticker}", dependencies=[limited("explain")])
    async def explain(ticker: str, lang: str = "en"):
        if lang not in LANGUAGES:
            raise HTTPException(400, f"lang must be one of {sorted(LANGUAGES)}")
        if _known(ticker) not in desk.results:
            raise HTTPException(404, "Run an analysis for this stock first")
        return await desk.explain(ticker, lang)

    @app.get("/api/portfolio")
    async def portfolio():
        closes = await asyncio.to_thread(desk.market.closes)
        probs = {s.ticker: base_rate(closes[s.ticker], closes[BENCHMARK_TICKER]).shrunk for s in WATCHLIST}
        probs.update({t: r["forecast"]["probability"] for t, r in desk.results.items()})
        return build_portfolio(probs, set(desk.results), closes)

    @app.get("/api/forecasts")
    async def forecasts():
        return desk.ledger

    def page(name: str):
        async def serve():
            return FileResponse(WEB_DIR / name)
        return serve

    app.get("/", include_in_schema=False)(page("index.html"))
    app.get("/terms", include_in_schema=False)(page("terms.html"))
    app.get("/privacy", include_in_schema=False)(page("privacy.html"))
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
