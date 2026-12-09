"""HTTP API and static web UI."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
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
    RATE_LIMIT_WINDOW_SECONDS,
    RATE_LIMITS,
    load_settings,
    load_state_path,
)
from desk.market.prices import SOURCE_NAME, MarketDataError, YahooMarket
from desk.market.stats import base_rate
from desk.market.universe import BY_TICKER, MARKET_WIDE, WATCHLIST
from desk.portfolio.risk import build_portfolio
from desk.research.llm import LLMError, LLMRouter
from desk.research.pipeline import LANGUAGES, Desk, FeedFullError
from desk.safety.guardrails import DISCLOSURE
from desk.safety.ratelimit import RateLimiter, client_address

WEB_DIR = Path(__file__).parent / "web"
PAGES = {"/": "index.html", "/terms": "terms.html", "/privacy": "privacy.html"}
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
# Errors from the desk's own layers, mapped to the HTTP status a client should see.
ERROR_STATUS: dict[type[Exception], tuple[int, str]] = {
    MarketDataError: (503, "Market data unavailable: "),
    LLMError: (502, "Model call failed: "),
    FeedFullError: (409, ""),
}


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


def _desk(request: Request) -> Desk:
    return request.app.state.desk


DeskDep = Annotated[Desk, Depends(_desk)]


def _limited(action: str) -> Callable[[Request], Awaitable[None]]:
    """Build a dependency that counts one request against the caller's limit for `action`."""

    async def check(request: Request) -> None:
        request.app.state.limiter.check(action, client_address(request))

    return check


def _known(ticker: str) -> str:
    if ticker not in BY_TICKER:
        raise HTTPException(404, f"{ticker} is not on the watchlist")
    return ticker


api = APIRouter(prefix="/api")


@api.get("/health")
async def health() -> dict[str, bool]:
    """Liveness check for Cloud Run."""
    return {"ok": True}


@api.get("/about")
async def about(desk: DeskDep) -> dict[str, Any]:
    """Describe the data source, models, risk limits, explanation languages and disclosure."""
    return {
        "data_source": SOURCE_NAME,
        "benchmark": BENCHMARK_TICKER,
        "models": desk.llm.describe() if desk.llm else {},
        "limits": {
            "max_position": MAX_POSITION_WEIGHT,
            "max_sector": MAX_SECTOR_WEIGHT,
            "min_cash": MIN_CASH_WEIGHT,
            "max_drawdown": MAX_DRAWDOWN_LIMIT,
        },
        "languages": {code: lang.label for code, lang in LANGUAGES.items()},
        "disclosure": DISCLOSURE,
    }


@api.get("/watchlist")
async def watchlist(desk: DeskDep) -> list[dict[str, Any]]:
    """Price, base rate and latest forecast for every watchlist stock."""
    return await desk.watchlist()


@api.get("/feed")
async def feed(desk: DeskDep) -> list[dict[str, Any]]:
    """Every live feed item with its current screening verdict."""
    return await desk.screened_feed()


@api.post("/feed", status_code=201, dependencies=[Depends(_limited("feed"))])
async def add_feed(item: FeedItemIn, desk: DeskDep) -> dict[str, Any]:
    """Add a news item, rumour or document to the live feed; it is screened straight away."""
    doc = await desk.add_feed_item(item.title, item.body, item.source_name, item.url, item.ticker)
    return doc.to_dict()


@api.post("/analyze/{ticker}", dependencies=[Depends(_limited("analyze"))])
async def analyze(ticker: str, request: Request, desk: DeskDep) -> dict[str, Any]:
    """Run the full debate for one stock. At most a few run at once to protect the model budget."""
    async with request.app.state.analyses:
        return await desk.analyze(_known(ticker))


@api.get("/report/{ticker}")
async def report(ticker: str, desk: DeskDep) -> dict[str, Any]:
    """Return the latest stored analysis for one stock."""
    found = desk.results.get(_known(ticker))
    if found is None:
        raise HTTPException(404, "No analysis yet for this stock")
    return found


@api.get("/explain/{ticker}", dependencies=[Depends(_limited("explain"))])
async def explain(ticker: str, desk: DeskDep, lang: str = "en") -> dict[str, Any]:
    """Explain the latest analysis in plain words, in one language."""
    if lang not in LANGUAGES:
        raise HTTPException(400, f"lang must be one of {sorted(LANGUAGES)}")
    if _known(ticker) not in desk.results:
        raise HTTPException(404, "Run an analysis for this stock first")
    return await desk.explain(ticker, lang)


@api.get("/portfolio")
async def portfolio(desk: DeskDep) -> dict[str, Any]:
    """Paper portfolio sized from the latest forecasts, or base rates where there is none."""
    closes = await asyncio.to_thread(desk.market.closes)
    probs = {s.ticker: base_rate(closes[s.ticker], closes[BENCHMARK_TICKER]).shrunk for s in WATCHLIST}
    probs.update({t: r["forecast"]["probability"] for t, r in desk.results.items()})
    return build_portfolio(probs, set(desk.results), closes)


@api.get("/forecasts")
async def forecasts(desk: DeskDep) -> list[dict[str, Any]]:
    """Every forecast the desk has made, with the date it resolves."""
    return desk.ledger


async def _security_headers(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Reject oversized bodies before they are read, and add the security headers to every response."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_REQUEST_BYTES:
        response: Response = JSONResponse(status_code=413, content={"detail": "Request body is too large"})
    else:
        response = await call_next(request)
    response.headers.update(SECURITY_HEADERS)
    return response


async def _desk_error(_: Request, exc: Exception) -> JSONResponse:
    status, prefix = next(v for cls, v in ERROR_STATUS.items() if isinstance(exc, cls))
    return JSONResponse(status_code=status, content={"detail": f"{prefix}{exc}"})


def _page(name: str) -> Callable[[], Awaitable[FileResponse]]:
    async def serve() -> FileResponse:
        return FileResponse(WEB_DIR / name)

    return serve


def create_app(desk: Desk | None = None, limits: dict[str, int] | None = None) -> FastAPI:
    """Build the FastAPI app. Tests pass a desk with fakes and tighter rate limits."""
    app = FastAPI(title="Signal Desk", description="Multi-agent AI research desk for Indian stocks. Education only.")
    app.state.desk = desk or Desk(YahooMarket(), LLMRouter(load_settings()), state_path=load_state_path())
    app.state.limiter = RateLimiter(limits or RATE_LIMITS, RATE_LIMIT_WINDOW_SECONDS)
    app.state.analyses = asyncio.Semaphore(MAX_CONCURRENT_ANALYSES)
    app.middleware("http")(_security_headers)
    for error in ERROR_STATUS:
        app.add_exception_handler(error, _desk_error)
    app.include_router(api)
    for path, name in PAGES.items():
        app.get(path, include_in_schema=False)(_page(name))
    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app
