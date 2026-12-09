"""Runtime settings and domain constants. One definition, imported everywhere."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# --- LLM providers ---------------------------------------------------------
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_GENERATE_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"
# Tried in order when the primary model is rate-limited or overloaded.
GROQ_FALLBACK_MODELS = ("openai/gpt-oss-20b",)
GEMINI_FALLBACK_MODELS = ("gemini-3.8-flash", "gemini-3.6-flash")
# The judge does the hardest reasoning, so it tries the strongest free model first.
# It is often overloaded, so it gets a short time cap before falling back.
DEFAULT_JUDGE_MODEL = "gemini-4-hydrogen"
# Vercel AI Gateway (OpenAI-compatible). It stands in for Gemini when there is no direct Gemini key.
# These models are on its free tier; Gemini 3+ models are not.
AI_GATEWAY_CHAT_URL = "https://ai-gateway.vercel.sh/v1/chat/completions"
DEFAULT_GATEWAY_MODEL = "google/gemini-2.5-flash"
GATEWAY_FALLBACK_MODELS = ("deepseek/deepseek-v3.1",)
DEFAULT_GATEWAY_JUDGE_MODEL = "openai/gpt-5"
LEAD_MODEL_TIMEOUT_SECONDS = 40.0
LLM_TIMEOUT_SECONDS = 45.0  # a healthy call takes 2 to 15 seconds; fail over instead of hanging
RETRY_AFTER_MAX_SECONDS = 20.0  # wait this long at most for a rate limit to reset before falling back
BUSY_COOLDOWN_SECONDS = 60.0  # skip an overloaded or timed-out model for this long
MAX_COOLDOWN_SECONDS = 3600.0  # re-check an exhausted or disabled model at least hourly
LLM_TEMPERATURE = 0.2
# List prices in US dollars per million tokens (input, output), read from the Vercel AI Gateway
# model list on 10 December 2026: the Groq endpoint for the gpt-oss models, the gateway's own
# route for the rest. Models missing here (such as direct Gemini free-tier models) are not priced.
MODEL_PRICES_USD_PER_MILLION = {
    "openai/gpt-oss-120b": (0.33, 0.71),
    "openai/gpt-oss-20b": (0.17, 0.36),
    "google/gemini-2.5-flash": (0.30, 2.50),
    "deepseek/deepseek-v3.1": (0.25, 0.95),
    "openai/gpt-5": (1.25, 10.00),
}
TOKENS_PER_MILLION = 1_000_000
USD_TO_INR = 92.43  # Yahoo Finance USDINR=X close on 9 December 2026
REUSE_UNCHANGED_SECONDS = 1800  # same evidence within this window returns the stored analysis, no model calls

# --- Market data -----------------------------------------------------------
BENCHMARK_TICKER = "^NSEI"
BENCHMARK_NAME = "NIFTY 50"
PRICE_HISTORY_PERIOD = "3y"
MARKET_CACHE_SECONDS = 900
MAX_NEWS_PER_TICKER = 6
TRADING_DAYS_PER_YEAR = 252

# --- Forecast --------------------------------------------------------------
FORECAST_HORIZON_DAYS = 20  # trading days, about 4 calendar weeks
FORECAST_HORIZON_LABEL = "4 weeks"
COIN_FLIP = 0.5  # the no-information probability every forecast is measured against
PRIOR_PSEUDO_COUNTS = 10  # per side; shrinks the historical base rate toward 50%
BACKTEST_MIN_WINDOWS = 8  # past windows a backtest forecast needs before it is scored
LOGIT_STEP_PER_WEIGHT = 0.08
MAX_TOTAL_LOGIT_SHIFT = 0.6
PROBABILITY_FLOOR = 0.15
PROBABILITY_CEILING = 0.85

# --- Paper portfolio and risk limits ----------------------------------------
PAPER_CAPITAL_INR = 1_000_000
MAX_POSITION_WEIGHT = 0.20
MAX_SECTOR_WEIGHT = 0.35
MIN_CASH_WEIGHT = 0.10
MAX_DRAWDOWN_LIMIT = 0.15
VAR_CONFIDENCE = 0.95

# --- Input limits for the live feed ------------------------------------------
FEED_TITLE_MAX = 200
FEED_BODY_MAX = 4000
FEED_SOURCE_MAX = 120
FEED_URL_MAX = 500
FEED_MAX_ITEMS = 200

# --- Abuse limits ------------------------------------------------------------
# Requests per client per window on the endpoints that spend model budget or add state.
RATE_LIMIT_WINDOW_SECONDS = 600
RATE_LIMITS = {"analyze": 12, "feed": 30, "explain": 20}
RATE_LIMIT_MAX_CLIENTS = 10_000  # forget idle clients past this many, so the table cannot grow without bound
# A full feed item is under 6 KB of JSON; 64 KB leaves room for escaped Unicode and rejects oversized bodies early.
MAX_REQUEST_BYTES = 64 * 1024


@dataclass(frozen=True)
class Settings:
    """API keys and model choices read from the environment."""

    groq_api_key: str
    gemini_api_key: str
    groq_model: str
    gemini_model: str
    judge_model: str
    gateway_api_key: str = ""
    gateway_model: str = DEFAULT_GATEWAY_MODEL
    gateway_judge_model: str = DEFAULT_GATEWAY_JUDGE_MODEL


def load_settings() -> Settings:
    """Read keys from the environment. Fails loudly if no provider is configured."""
    groq_key = os.environ.get("GROQ_API_KEY", "").strip()
    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    gateway_key = os.environ.get("AI_GATEWAY_API_KEY", "").strip()
    if not (groq_key or gemini_key or gateway_key):
        raise RuntimeError("Set GROQ_API_KEY, GEMINI_API_KEY and/or AI_GATEWAY_API_KEY (see .env.example).")
    return Settings(
        groq_api_key=groq_key,
        gemini_api_key=gemini_key,
        groq_model=os.environ.get("GROQ_MODEL", DEFAULT_GROQ_MODEL).strip(),
        gemini_model=os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL).strip(),
        judge_model=os.environ.get("GEMINI_JUDGE_MODEL", DEFAULT_JUDGE_MODEL).strip(),
        gateway_api_key=gateway_key,
        gateway_model=os.environ.get("AI_GATEWAY_MODEL", DEFAULT_GATEWAY_MODEL).strip(),
        gateway_judge_model=os.environ.get("AI_GATEWAY_JUDGE_MODEL", DEFAULT_GATEWAY_JUDGE_MODEL).strip(),
    )


def load_state_path() -> Path | None:
    """Return where live state is saved between restarts (`STATE_PATH`), or None to keep it in memory only."""
    value = os.environ.get("STATE_PATH", "").strip()
    return Path(value) if value else None
