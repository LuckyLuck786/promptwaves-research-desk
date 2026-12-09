"""Minimal JSON-mode clients for Groq and Gemini over plain HTTPS, with provider fallback.

Debate roles are split across two model families on purpose: different models make
different mistakes, which makes the debate less of an echo chamber.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass

import httpx

from desk.config import (
    GEMINI_FALLBACK_MODELS, GEMINI_GENERATE_URL, GROQ_CHAT_URL, GROQ_FALLBACK_MODELS, LLM_TEMPERATURE,
    LLM_TIMEOUT_SECONDS, Settings,
)

GROQ = "groq"
GEMINI = "gemini"
GPT_OSS_PREFIX = "openai/gpt-oss"
JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)


class LLMError(RuntimeError):
    pass


@dataclass
class Usage:
    role: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    seconds: float
    fallback: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def parse_json(text: str) -> dict:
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


class LLMRouter:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self._s = settings
        self._client = client or httpx.AsyncClient(timeout=LLM_TIMEOUT_SECONDS)

    @property
    def providers(self) -> list[str]:
        return [p for p, key in ((GROQ, self._s.groq_api_key), (GEMINI, self._s.gemini_api_key)) if key]

    def models(self, provider: str) -> list[str]:
        """Primary model first, then fallbacks. Each model has its own rate limit and capacity."""
        primary, extra = ((self._s.groq_model, GROQ_FALLBACK_MODELS) if provider == GROQ
                          else (self._s.gemini_model, GEMINI_FALLBACK_MODELS))
        return [primary] + [m for m in extra if m != primary]

    def describe(self) -> dict[str, str]:
        return {p: " > ".join(self.models(p)) for p in self.providers}

    async def json(self, role: str, prefer: str, system: str, user: str) -> tuple[dict, Usage]:
        order = [prefer] if prefer in self.providers else []
        order += [p for p in self.providers if p not in order]
        attempts = [(p, m) for p in order for m in self.models(p)]
        errors = []
        for n, (provider, model) in enumerate(attempts):
            started = time.perf_counter()
            try:
                call = self._groq if provider == GROQ else self._gemini
                text, tokens_in, tokens_out = await call(model, system, user)
                usage = Usage(role, provider, model, tokens_in, tokens_out,
                              round(time.perf_counter() - started, 2), fallback=n > 0)
                return parse_json(text), usage
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                errors.append(f"{model}: {type(exc).__name__}")
            except httpx.HTTPStatusError as exc:
                errors.append(f"{model}: HTTP {exc.response.status_code} {exc.response.text[:160]}")
            except (LLMError, json.JSONDecodeError) as exc:
                errors.append(f"{model}: {exc}")
        raise LLMError(f"All models failed for {role}: " + " | ".join(errors))

    async def _groq(self, model: str, system: str, user: str) -> tuple[str, int, int]:
        extra = {"reasoning_effort": "low", "include_reasoning": False} if model.startswith(GPT_OSS_PREFIX) else {}
        resp = await self._client.post(
            GROQ_CHAT_URL,
            headers={"Authorization": f"Bearer {self._s.groq_api_key}"},
            json={
                "model": model,
                "temperature": LLM_TEMPERATURE,
                "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                **extra,
            },
        )
        resp.raise_for_status()
        body = resp.json()
        usage = body.get("usage") or {}
        return body["choices"][0]["message"]["content"], usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)

    async def _gemini(self, model: str, system: str, user: str) -> tuple[str, int, int]:
        resp = await self._client.post(
            GEMINI_GENERATE_URL.format(model=model),
            headers={"x-goog-api-key": self._s.gemini_api_key},
            json={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {
                    "temperature": LLM_TEMPERATURE, "responseMimeType": "application/json",
                    "thinkingConfig": {"thinkingLevel": "low"},
                },
            },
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
