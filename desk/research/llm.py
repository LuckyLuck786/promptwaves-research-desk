"""Minimal JSON-mode clients for Groq and Gemini over plain HTTPS, with provider fallback.

Debate roles are split across two model families on purpose: different models make
different mistakes, which makes the debate less of an echo chamber.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from http import HTTPStatus
from typing import Any

import httpx

from desk.config import (
    AI_GATEWAY_CHAT_URL,
    BUSY_COOLDOWN_SECONDS,
    GATEWAY_FALLBACK_MODELS,
    GEMINI_FALLBACK_MODELS,
    GEMINI_GENERATE_URL,
    GROQ_CHAT_URL,
    GROQ_FALLBACK_MODELS,
    LEAD_MODEL_TIMEOUT_SECONDS,
    LLM_TEMPERATURE,
    LLM_TIMEOUT_SECONDS,
    MAX_COOLDOWN_SECONDS,
    RETRY_AFTER_MAX_SECONDS,
    Settings,
)

GROQ = "groq"
GEMINI = "gemini"
GATEWAY = "vercel"
GPT_OSS_PREFIX = "openai/gpt-oss"
JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)
log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    """Raised when every model for a role has failed."""


@dataclass
class Usage:
    """Tokens, time and fallbacks for one model call, shown in the run details."""

    role: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    seconds: float
    fallback: bool = False
    skipped: list[str] = field(default_factory=list)  # models tried first and why they failed

    def to_dict(self) -> dict[str, Any]:
        """Return the usage record as plain JSON-ready data."""
        return asdict(self)


def parse_json(text: str) -> dict[str, Any]:
    """Parse the first JSON object in a model reply, tolerating code fences and chatter."""
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        match = JSON_BLOCK.search(text or "")
        if not match:
            raise LLMError(f"Model did not return JSON: {text[:200]!r}") from None
        value = json.loads(match.group(0))
    if not isinstance(value, dict):
        raise LLMError("Model returned JSON that is not an object")
    return value


FAILURE_LABELS = {
    402: "out of prepaid credit",
    429: "rate limited",
    503: "overloaded",
    500: "server error",
    403: "not enabled",
    404: "unavailable",
}
LASTING_FAILURES = (HTTPStatus.PAYMENT_REQUIRED, HTTPStatus.FORBIDDEN, HTTPStatus.NOT_FOUND)


def _short(exc: Exception) -> str:
    """Say in a few words, for the run report, why a model was skipped."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return f"{FAILURE_LABELS.get(code, 'failed')} (HTTP {code})"
    if isinstance(exc, httpx.TimeoutException):
        return "timed out"
    return "bad response"


def retry_after(response: httpx.Response) -> float | None:
    """Seconds to wait: Groq sends a retry-after header, Gemini a retryDelay like "62497s" in the body."""
    try:
        return float(response.headers.get("retry-after", ""))
    except ValueError:
        pass
    try:
        details = response.json().get("error", {}).get("details", [])
        delay = next(d["retryDelay"] for d in details if isinstance(d, dict) and "retryDelay" in d)
        return float(str(delay).rstrip("s"))
    except (ValueError, AttributeError, StopIteration, TypeError, KeyError):
        return None


def cooldown_for(exc: Exception) -> float:
    """How long to skip a model after this failure. 0 means try it again next time."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == HTTPStatus.TOO_MANY_REQUESTS:
            return min(retry_after(exc.response) or BUSY_COOLDOWN_SECONDS, MAX_COOLDOWN_SECONDS)
        if code in LASTING_FAILURES:  # billing, access or model problems don't clear in minutes
            return MAX_COOLDOWN_SECONDS
        return BUSY_COOLDOWN_SECONDS if code >= HTTPStatus.INTERNAL_SERVER_ERROR else 0.0
    return BUSY_COOLDOWN_SECONDS if isinstance(exc, (httpx.TimeoutException, httpx.TransportError)) else 0.0


@dataclass(frozen=True)
class _Request:
    """One model call: which model, what it is asked and how long it may take."""

    model: str
    system: str
    user: str
    timeout: float


# Failures that mean "try the next model", not "stop".
RECOVERABLE_ERRORS = (
    httpx.TimeoutException,
    httpx.TransportError,
    httpx.HTTPStatusError,
    LLMError,
    json.JSONDecodeError,
)


class LLMRouter:
    """Routes each role to a provider and fails over across models and providers."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._s = settings
        self._client = client or httpx.AsyncClient(timeout=LLM_TIMEOUT_SECONDS)
        self._resting: dict[str, float] = {}  # model -> monotonic time it may be tried again

    @property
    def providers(self) -> list[str]:
        """Providers with a configured key, in preference order."""
        keys = ((GROQ, self._s.groq_api_key), (GEMINI, self._s.gemini_api_key), (GATEWAY, self._s.gateway_api_key))
        return [p for p, key in keys if key]

    def models(self, provider: str) -> list[str]:
        """Primary model first, then fallbacks. Each model has its own rate limit and capacity."""
        primary, extra = {
            GROQ: (self._s.groq_model, GROQ_FALLBACK_MODELS),
            GEMINI: (self._s.gemini_model, GEMINI_FALLBACK_MODELS),
            GATEWAY: (self._s.gateway_model, GATEWAY_FALLBACK_MODELS),
        }[provider]
        return [primary] + [m for m in extra if m != primary]

    def _stand_in(self, prefer: str) -> str:
        """Hand the Gemini roles to the gateway when there is no direct Gemini key."""
        if prefer == GEMINI and GEMINI not in self.providers and GATEWAY in self.providers:
            return GATEWAY
        return prefer

    @property
    def judge_model(self) -> str | None:
        """The stronger model the judge tries first, if one is configured."""
        if GEMINI in self.providers:
            return self._s.judge_model or None
        if GATEWAY in self.providers:
            return self._s.gateway_judge_model or None
        return None

    def describe(self) -> dict[str, str]:
        """Model chains per provider, for the About line and run details."""
        models = {p: " > ".join(self.models(p)) for p in self.providers}
        if self.judge_model:
            models["judge"] = f"{self.judge_model} first"
        return models

    async def json(
        self, role: str, prefer: str, system: str, user: str, lead_model: str | None = None
    ) -> tuple[dict[str, Any], Usage]:
        """Try `lead_model` (time-capped), then the preferred provider's models, then the other provider's."""
        attempts = self._attempts(self._stand_in(prefer), lead_model)
        intended = attempts[0] if attempts else None
        now = time.monotonic()
        # If every model is resting, try them all rather than fail outright.
        any_ready = any(self._resting.get(m, 0.0) <= now for _, m in attempts)
        errors: list[str] = []
        skipped: list[str] = []
        pending = list(attempts)
        while pending:
            provider, model = pending.pop(0)
            if any_ready and self._resting.get(model, 0.0) > now:
                skipped.append(f"{model} resting after a recent limit")
                continue
            started = time.perf_counter()
            timeout = LEAD_MODEL_TIMEOUT_SECONDS if model == lead_model else LLM_TIMEOUT_SECONDS
            try:
                text, tokens_in, tokens_out = await self._call(provider, _Request(model, system, user, timeout))
                self._resting.pop(model, None)
                data = parse_json(text)
            except RECOVERABLE_ERRORS as exc:
                errors.append(f"{model} {self._note_failure(role, model, exc)}")
                skipped.append(errors[-1])
                if isinstance(exc, httpx.TimeoutException) and model != lead_model:
                    # A timeout usually means the whole provider is congested, so try the other one next.
                    pending.sort(key=lambda attempt: attempt[0] == provider)
                continue
            seconds = round(time.perf_counter() - started, 2)
            fallback = (provider, model) != intended
            usage = Usage(role, provider, model, tokens_in, tokens_out, seconds, fallback=fallback, skipped=skipped)
            return data, usage
        raise LLMError(f"All models failed for {role}: " + ", ".join(errors))

    def _attempts(self, prefer: str, lead_model: str | None) -> list[tuple[str, str]]:
        """Order every (provider, model) pair: the lead model, the preferred provider's models, then the rest."""
        order = [prefer] if prefer in self.providers else []
        order += [p for p in self.providers if p not in order]
        attempts = [(p, m) for p in order for m in self.models(p)]
        if lead_model and order and order[0] == prefer:
            attempts = [(prefer, lead_model)] + [a for a in attempts if a != (prefer, lead_model)]
        return attempts

    def _note_failure(self, role: str, model: str, exc: Exception) -> str:
        """Log a failed call, rest the model if the failure will last, and return a short reason."""
        # Provider error bodies carry account details, so they go to the server log only.
        detail = (
            f"HTTP {exc.response.status_code} {exc.response.text[:160]}"
            if isinstance(exc, httpx.HTTPStatusError)
            else str(exc) or type(exc).__name__
        )
        log.warning("%s: %s failed: %s", role, model, detail)
        if rest := cooldown_for(exc):
            self._resting[model] = time.monotonic() + rest
        return _short(exc)

    async def _call(self, provider: str, request: _Request) -> tuple[str, int, int]:
        """Make one model call. A rate limit with a short retry-after is waited out once rather than failing over."""
        call = {GROQ: self._groq, GEMINI: self._gemini, GATEWAY: self._gateway}[provider]
        try:
            return await call(request)
        except httpx.HTTPStatusError as exc:
            wait = retry_after(exc.response)
            if (
                exc.response.status_code != HTTPStatus.TOO_MANY_REQUESTS
                or wait is None
                or wait > RETRY_AFTER_MAX_SECONDS
            ):
                raise
        await asyncio.sleep(wait)
        return await call(request)

    async def _groq(self, request: _Request) -> tuple[str, int, int]:
        is_gpt_oss = request.model.startswith(GPT_OSS_PREFIX)
        extra = {"reasoning_effort": "low", "include_reasoning": False} if is_gpt_oss else {}
        return await self._chat(GROQ_CHAT_URL, self._s.groq_api_key, request, {"temperature": LLM_TEMPERATURE, **extra})

    async def _gateway(self, request: _Request) -> tuple[str, int, int]:
        # Low reasoning effort keeps Gemini 2.5 Flash from running out of tokens mid-JSON.
        # No temperature: reasoning models such as GPT-5 only accept the default.
        return await self._chat(AI_GATEWAY_CHAT_URL, self._s.gateway_api_key, request, {"reasoning_effort": "low"})

    async def _chat(self, url: str, key: str, request: _Request, extra: dict[str, Any]) -> tuple[str, int, int]:
        """Make one OpenAI-compatible chat completion in JSON mode."""
        resp = await self._client.post(
            url,
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": request.model,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": request.system},
                    {"role": "user", "content": request.user},
                ],
                **extra,
            },
            timeout=request.timeout,
        )
        resp.raise_for_status()
        body = resp.json()
        usage = body.get("usage") or {}
        return (
            body["choices"][0]["message"]["content"],
            usage.get("prompt_tokens", 0),
            usage.get("completion_tokens", 0),
        )

    async def _gemini(self, request: _Request) -> tuple[str, int, int]:
        resp = await self._client.post(
            GEMINI_GENERATE_URL.format(model=request.model),
            headers={"x-goog-api-key": self._s.gemini_api_key},
            json={
                "systemInstruction": {"parts": [{"text": request.system}]},
                "contents": [{"role": "user", "parts": [{"text": request.user}]}],
                # No temperature: Gemini 3+ is tuned for the default and newer models reject it.
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "thinkingConfig": {"thinkingLevel": "low"},
                },
            },
            timeout=request.timeout,
        )
        resp.raise_for_status()
        body = resp.json()
        candidates = body.get("candidates") or []
        if not candidates:
            raise LLMError(f"Gemini returned no candidates: {json.dumps(body)[:200]}")
        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        meta = body.get("usageMetadata") or {}
        return text, meta.get("promptTokenCount", 0), meta.get("candidatesTokenCount", 0)
