import asyncio
import json

import httpx
import pytest

from desk.config import Settings
from desk.research.llm import GATEWAY, GEMINI, GROQ, LLMError, LLMRouter

SETTINGS = Settings(groq_api_key="g", gemini_api_key="m", groq_model="gq", gemini_model="gm", judge_model="gj")
OK_GROQ = {"choices": [{"message": {"content": '{"ok": true}'}}], "usage": {"prompt_tokens": 5, "completion_tokens": 2}}
OK_GEMINI = {"candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}], "usageMetadata": {}}


GATEWAY_ONLY_GEMINI = Settings(
    groq_api_key="g",
    gemini_api_key="",
    groq_model="gq",
    gemini_model="gm",
    judge_model="gj",
    gateway_api_key="v",
    gateway_model="vg",
    gateway_judge_model="vj",
)


def router(script: dict[str, list[httpx.Response]], settings: Settings = SETTINGS):
    """Each model answers with its scripted responses in order; unknown models get 403."""
    calls: list[tuple[str, dict]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        model = body.get("model") or request.url.path.split("/models/")[1].split(":")[0]
        calls.append((model, body))
        queue = script.get(model) or [httpx.Response(403, json={"error": "blocked"})]
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    return LLMRouter(settings, httpx.AsyncClient(transport=httpx.MockTransport(handle))), calls


def run(r: LLMRouter, prefer: str, lead: str | None = None):
    return asyncio.run(r.json("judge", prefer, "system", "user", lead_model=lead))


def test_lead_model_is_tried_first_and_falls_back_when_overloaded():
    r, calls = router(
        {"gj": [httpx.Response(503, json={"error": "high demand"})], "gm": [httpx.Response(200, json=OK_GEMINI)]}
    )
    data, usage = run(r, GEMINI, lead="gj")
    assert data == {"ok": True}
    assert [m for m, _ in calls] == ["gj", "gm"]
    assert usage.model == "gm"
    assert usage.fallback
    assert usage.skipped == ["gj overloaded (HTTP 503)"]


def test_a_timeout_tries_the_other_provider_before_more_models_of_the_same_one():
    r, calls = router({"gm": [httpx.ReadTimeout("slow")], "gq": [httpx.Response(200, json=OK_GROQ)]})
    _, usage = run(r, GEMINI)
    assert [m for m, _ in calls] == ["gm", "gq"]
    assert usage.provider == GROQ
    assert usage.skipped == ["gm timed out"]


def test_a_lead_model_timeout_still_falls_back_within_its_provider():
    r, calls = router({"gj": [httpx.ReadTimeout("slow")], "gm": [httpx.Response(200, json=OK_GEMINI)]})
    _, usage = run(r, GEMINI, lead="gj")
    assert [m for m, _ in calls] == ["gj", "gm"]
    assert usage.provider == GEMINI


def test_gateway_takes_the_gemini_roles_when_there_is_no_gemini_key():
    r, calls = router({"vg": [httpx.Response(200, json=OK_GROQ)]}, GATEWAY_ONLY_GEMINI)
    _, usage = run(r, GEMINI)
    assert usage.provider == GATEWAY
    assert usage.model == "vg"
    assert not usage.fallback
    assert calls[0][1]["reasoning_effort"] == "low"
    assert "temperature" not in calls[0][1]
    assert r.describe() == {
        "groq": "gq > openai/gpt-oss-20b",
        "vercel": "vg > deepseek/deepseek-v3.1",
        "judge": "vj first",
    }


def test_gateway_judge_model_is_tried_first_then_the_gateway_chain():
    r, calls = router(
        {"vj": [httpx.Response(503, json={})], "vg": [httpx.Response(200, json=OK_GROQ)]}, GATEWAY_ONLY_GEMINI
    )
    _, usage = run(r, GEMINI, lead=r.judge_model)
    assert [m for m, _ in calls] == ["vj", "vg"]
    assert usage.provider == GATEWAY


def test_rate_limited_groq_roles_fall_over_to_the_gateway():
    limited = httpx.Response(429, headers={"retry-after": "60"}, json={})
    r, calls = router(
        {"gq": [limited], "openai/gpt-oss-20b": [limited], "vg": [httpx.Response(200, json=OK_GROQ)]},
        GATEWAY_ONLY_GEMINI,
    )
    _, usage = run(r, GROQ)
    assert [m for m, _ in calls] == ["gq", "openai/gpt-oss-20b", "vg"]
    assert usage.provider == GATEWAY


def test_failure_message_names_the_problem_without_the_provider_body():
    limited = httpx.Response(429, json={"error": {"message": "Rate limit reached in organization org_123"}})
    r, _ = router({"gq": [limited], "gm": [limited]})
    with pytest.raises(LLMError) as failure:
        run(r, GROQ)
    assert str(failure.value).startswith("All models failed for judge: gq rate limited (HTTP 429), ")
    assert "org_123" not in str(failure.value)


def test_short_rate_limit_is_waited_out_on_the_same_model():
    limited = httpx.Response(429, headers={"retry-after": "0"}, json={"error": "tpm"})
    r, calls = router({"gq": [limited, httpx.Response(200, json=OK_GROQ)]})
    _, usage = run(r, GROQ)
    assert [m for m, _ in calls] == ["gq", "gq"]
    assert usage.provider == GROQ
    assert not usage.fallback


def test_long_rate_limit_fails_over_instead_of_waiting():
    limited = httpx.Response(429, headers={"retry-after": "600"}, json={"error": "daily"})
    r, calls = router({"gq": [limited], "gm": [httpx.Response(200, json=OK_GEMINI)]})
    _, usage = run(r, GROQ)
    assert [m for m, _ in calls].count("gq") == 1
    assert usage.provider == GEMINI
    assert usage.fallback


def test_gemini_requests_leave_temperature_at_the_model_default():
    r, calls = router({"gm": [httpx.Response(200, json=OK_GEMINI)]})
    run(r, GEMINI)
    assert "temperature" not in calls[0][1]["generationConfig"]


def test_gemini_daily_limit_puts_the_model_to_rest_for_later_calls():
    exhausted = httpx.Response(429, json={"error": {"details": [{"retryDelay": "62497s"}]}})
    r, calls = router({"gm": [exhausted], "gemini-3.8-flash": [httpx.Response(200, json=OK_GEMINI)]})
    _, first = run(r, GEMINI)
    _, second = run(r, GEMINI)
    assert [m for m, _ in calls] == ["gm", "gemini-3.8-flash", "gemini-3.8-flash"]
    assert first.model == second.model == "gemini-3.8-flash"
    assert second.fallback
    assert second.skipped == ["gm resting after a recent limit"]


def test_gemini_out_of_prepaid_credit_rests_and_groq_answers():
    unpaid = httpx.Response(402, json={"error": {"message": "Your prepayment credits are depleted."}})
    r, calls = router({"gm": [unpaid], "gq": [httpx.Response(200, json=OK_GROQ)]})
    _, first = run(r, GEMINI)
    _, second = run(r, GEMINI)
    assert first.provider == second.provider == GROQ
    assert "gm out of prepaid credit (HTTP 402)" in first.skipped
    assert [m for m, _ in calls].count("gm") == 1  # not retried on the second call


def test_short_gemini_retry_delay_in_the_body_is_waited_out():
    limited = httpx.Response(429, json={"error": {"details": [{"retryDelay": "0s"}]}})
    r, calls = router({"gm": [limited, httpx.Response(200, json=OK_GEMINI)]})
    _, usage = run(r, GEMINI)
    assert [m for m, _ in calls] == ["gm", "gm"]
    assert not usage.fallback


def test_resting_models_of_the_other_provider_are_not_reported():
    exhausted = httpx.Response(429, json={"error": {"details": [{"retryDelay": "600s"}]}})
    r, _ = router(
        {
            "gm": [exhausted],
            "gemini-3.8-flash": [exhausted],
            "gemini-3.6-flash": [exhausted],
            "gq": [httpx.Response(200, json=OK_GROQ)],
        }
    )
    run(r, GEMINI)  # puts every Gemini model to rest, answered by Groq
    _, usage = run(r, GROQ)
    assert usage.model == "gq"
    assert usage.skipped == []
    assert not usage.fallback
