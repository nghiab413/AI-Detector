"""Unit tests for HttpDeepSeekClient (MockTransport), retries, breaker, budget & secret canary."""

import json

import httpx
import pytest
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.core.logging import configure_logging, register_redacted_secrets
from app.services.deepseek import (
    ChatMessage,
    CircuitBreaker,
    DeepSeekBudgetExceededError,
    DeepSeekCircuitOpenError,
    DeepSeekInvalidOutputError,
    DeepSeekTimeoutError,
    DeepSeekUpstreamError,
    HttpDeepSeekClient,
    InMemoryTokenBudgetTracker,
)

CANARY_KEY = "sk-canary-deepseek-phase7-secret-99887766"  # gitleaks:allow


class _SampleOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ai_likelihood: float = Field(ge=0.0, le=1.0)
    rationale: str


def _ok_completion(content: str, total_tokens: int = 240) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "id": "chatcmpl-test",
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {
                "prompt_tokens": total_tokens // 2,
                "completion_tokens": total_tokens - (total_tokens // 2),
                "total_tokens": total_tokens,
            },
        },
    )


def _sample_messages() -> list[ChatMessage]:
    return [
        ChatMessage(role="system", content="Return JSON only."),
        ChatMessage(role="user", content="Evaluate this text."),
    ]


async def test_deepseek_200_and_code_fence_json_success() -> None:
    """Valid 200 JSON (including fenced JSON) parses into strict Pydantic model & records tokens."""
    seen_auth: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("authorization", ""))
        return _ok_completion(
            '```json\n{"ai_likelihood": 0.65, "rationale": "Phong cách khá đều."}\n```',
            total_tokens=320,
        )

    budget = InMemoryTokenBudgetTracker(daily_limit=10_000)
    client = HttpDeepSeekClient(
        api_key=SecretStr(CANARY_KEY),
        transport=httpx.MockTransport(handler),
        budget_tracker=budget,
    )
    res = await client.complete_json(
        messages=_sample_messages(),
        response_model=_SampleOut,
        user_id="user-1",
    )
    assert res.parsed.ai_likelihood == 0.65
    assert res.usage.total_tokens == 320
    assert await budget.get_usage("user-1") == 320
    assert seen_auth == [f"Bearer {CANARY_KEY}"]


async def test_deepseek_429_retry_succeeds_and_exhausted_fails() -> None:
    """429 retries with backoff and succeeds; exhausted retries raise DeepSeekUpstreamError."""
    attempts = {"n": 0}

    def retry_then_ok(_request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        if attempts["n"] < 3:
            return httpx.Response(429, headers={"Retry-After": "0"}, text="rate limited")
        return _ok_completion(json.dumps({"ai_likelihood": 0.4, "rationale": "Ổn định."}))

    client_ok = HttpDeepSeekClient(
        api_key=SecretStr(CANARY_KEY),
        max_retries=3,
        retry_base_seconds=0.01,
        transport=httpx.MockTransport(retry_then_ok),
    )
    res = await client_ok.complete_json(messages=_sample_messages(), response_model=_SampleOut)
    assert attempts["n"] == 3
    assert res.parsed.ai_likelihood == 0.4

    # Exhausted 429 fails cleanly
    client_fail = HttpDeepSeekClient(
        api_key=SecretStr(CANARY_KEY),
        max_retries=1,
        retry_base_seconds=0.01,
        transport=httpx.MockTransport(lambda _r: httpx.Response(429, text="still limited")),
    )
    with pytest.raises(DeepSeekUpstreamError) as exc_info:
        await client_fail.complete_json(messages=_sample_messages(), response_model=_SampleOut)
    assert exc_info.value.status_code == 429


async def test_deepseek_500_opens_circuit_breaker_and_timeout_handled() -> None:
    """Consecutive 500s open circuit breaker; timeouts raise DeepSeekTimeoutError."""
    calls = {"n": 0}

    def always_500(_request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(500, text="internal server error")

    breaker = CircuitBreaker(failure_threshold=2, recovery_seconds=60.0)
    client = HttpDeepSeekClient(
        api_key=SecretStr(CANARY_KEY),
        max_retries=0,
        retry_base_seconds=0.01,
        circuit_breaker=breaker,
        transport=httpx.MockTransport(always_500),
    )
    for _ in range(2):
        with pytest.raises(DeepSeekUpstreamError):
            await client.complete_json(messages=_sample_messages(), response_model=_SampleOut)
    assert calls["n"] == 2
    assert breaker.is_open is True

    # Next call must fail fast without touching upstream
    with pytest.raises(DeepSeekCircuitOpenError):
        await client.complete_json(messages=_sample_messages(), response_model=_SampleOut)
    assert calls["n"] == 2

    # Timeout handling
    def raise_timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(f"timeout with {CANARY_KEY}", request=request)

    timeout_client = HttpDeepSeekClient(
        api_key=SecretStr(CANARY_KEY),
        max_retries=1,
        retry_base_seconds=0.01,
        transport=httpx.MockTransport(raise_timeout),
    )
    with pytest.raises(DeepSeekTimeoutError) as t_exc:
        await timeout_client.complete_json(messages=_sample_messages(), response_model=_SampleOut)
    assert CANARY_KEY not in str(t_exc.value)


@pytest.mark.parametrize(
    "bad_content",
    [
        "not valid json at all {{{",
        json.dumps({"ai_likelihood": 0.5}),  # missing rationale
        json.dumps({"ai_likelihood": 0.5, "rationale": "ok", "unexpected": 123}),  # extra field
        json.dumps({"ai_likelihood": 1.8, "rationale": "out of range"}),  # > 1.0
        "",
    ],
)
async def test_deepseek_malformed_or_schema_invalid_json_rejected(bad_content: str) -> None:
    """Malformed JSON, missing fields, extra fields, and out-of-range values raise cleanly."""
    client = HttpDeepSeekClient(
        api_key=SecretStr(CANARY_KEY),
        max_retries=0,
        transport=httpx.MockTransport(lambda _r: _ok_completion(bad_content)),
    )
    with pytest.raises(DeepSeekInvalidOutputError):
        await client.complete_json(messages=_sample_messages(), response_model=_SampleOut)


async def test_deepseek_stream_and_canary_secret_never_leaks(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """SSE stream redacts deltas; canary key never leaks in repr, logs, errors, or output."""
    register_redacted_secrets([CANARY_KEY])
    configure_logging("INFO")

    sse_body = (
        f"data: {json.dumps({'choices': [{'delta': {'content': 'Xin chào '}}]})}\n\n"
        f"data: {json.dumps({'choices': [{'delta': {'content': f'key={CANARY_KEY}'}}]})}\n\n"
        "data: [DONE]\n\n"
    )
    budget = InMemoryTokenBudgetTracker(daily_limit=5_000)
    client = HttpDeepSeekClient(
        api_key=SecretStr(CANARY_KEY),
        budget_tracker=budget,
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                content=sse_body.encode("utf-8"),
            )
        ),
    )

    assert CANARY_KEY not in repr(client)
    assert "[REDACTED]" in repr(client)

    chunks = [
        chunk async for chunk in client.stream(messages=_sample_messages(), user_id="stream-user")
    ]
    joined = "".join(chunks)
    assert "Xin chào " in joined
    assert CANARY_KEY not in joined
    assert "[REDACTED]" in joined
    assert await budget.get_usage("stream-user") > 0

    # Trigger 401 error echoing canary and check exception + stdout logs
    err_client = HttpDeepSeekClient(
        api_key=SecretStr(CANARY_KEY),
        max_retries=0,
        transport=httpx.MockTransport(lambda _r: httpx.Response(401, text=f"bad {CANARY_KEY}")),
    )
    with pytest.raises(DeepSeekUpstreamError) as exc_info:
        await err_client.complete_json(messages=_sample_messages(), response_model=_SampleOut)
    assert CANARY_KEY not in str(exc_info.value)

    captured = capsys.readouterr()
    assert CANARY_KEY not in captured.out
    assert CANARY_KEY not in captured.err


async def test_daily_token_budget_enforced_with_clear_error() -> None:
    """Exceeding daily user token budget raises DeepSeekBudgetExceededError pre-request."""
    upstream_hits = {"n": 0}

    def handler(_request: httpx.Request) -> httpx.Response:
        upstream_hits["n"] += 1
        return _ok_completion(
            json.dumps({"ai_likelihood": 0.3, "rationale": "OK"}), total_tokens=900
        )

    budget = InMemoryTokenBudgetTracker(daily_limit=1_000)
    client = HttpDeepSeekClient(
        api_key=SecretStr(CANARY_KEY),
        budget_tracker=budget,
        transport=httpx.MockTransport(handler),
    )
    await client.complete_json(
        messages=_sample_messages(), response_model=_SampleOut, user_id="u-budget", max_tokens=200
    )
    assert upstream_hits["n"] == 1

    with pytest.raises(DeepSeekBudgetExceededError) as exc_info:
        await client.complete_json(
            messages=_sample_messages(),
            response_model=_SampleOut,
            user_id="u-budget",
            max_tokens=200,
        )
    assert "hạn mức" in str(exc_info.value).lower()
    assert upstream_hits["n"] == 1
