"""Async DeepSeek API client (httpx), circuit breaker, daily token budget & FakeDeepSeekClient."""

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol, TypeVar

import httpx
import structlog
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError
from redis.asyncio import Redis

from app.core.config import Settings
from app.services.prompt_guard import sanitize_llm_output

logger = structlog.get_logger(__name__)

TModel = TypeVar("TModel", bound=BaseModel)

_CODE_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)
_RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


class ChatMessage(BaseModel):
    """Single chat message sent to DeepSeek OpenAI-compatible endpoint."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True, slots=True)
class TokenUsage:
    """Prompt and completion token usage returned (or estimated) by DeepSeek."""

    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


@dataclass(frozen=True, slots=True)
class JsonCompletionResult[TModel: BaseModel]:
    """Validated Pydantic object returned by `DeepSeekClient.complete_json`."""

    parsed: TModel
    usage: TokenUsage
    model: str


class DeepSeekError(Exception):
    """Base error for DeepSeek client failures with automatic secret redaction."""

    def __init__(self, message: str, *, extra_secrets: Sequence[str] = ()) -> None:
        safe = sanitize_llm_output(message, extra_secrets=extra_secrets)
        super().__init__(safe)


class DeepSeekBudgetExceededError(DeepSeekError):
    """Raised when a user exhausts their daily DeepSeek token budget."""

    def __init__(self, *, used: int, limit: int) -> None:
        self.used = used
        self.limit = limit
        super().__init__(
            f"Đã vượt hạn mức sử dụng AI trong ngày ({used}/{limit} token). "
            "Vui lòng thử lại vào ngày mai."
        )


class DeepSeekCircuitOpenError(DeepSeekError):
    """Raised when the DeepSeek circuit breaker is open due to consecutive upstream errors."""


class DeepSeekTimeoutError(DeepSeekError):
    """Raised when the DeepSeek API request exceeds the configured timeout."""


class DeepSeekUpstreamError(DeepSeekError):
    """Raised when DeepSeek returns a non-success HTTP status after retries."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        extra_secrets: Sequence[str] = (),
    ) -> None:
        self.status_code = status_code
        super().__init__(message, extra_secrets=extra_secrets)


class DeepSeekInvalidOutputError(DeepSeekError):
    """Raised when DeepSeek returns malformed JSON or schema-invalid content."""


class TokenBudgetTracker(Protocol):
    """Per-user daily token budget enforcement interface."""

    async def check_available(self, user_id: str, estimated_tokens: int) -> None:
        """Raise DeepSeekBudgetExceededError if the user cannot afford estimated_tokens."""
        ...

    async def record_usage(self, user_id: str, tokens: int) -> int:
        """Add consumed tokens to today's usage and return updated daily total."""
        ...

    async def get_usage(self, user_id: str) -> int:
        """Return tokens already consumed by user_id today."""
        ...


class InMemoryTokenBudgetTracker:
    """In-memory per-user daily token budget tracker for unit tests and local runs."""

    def __init__(self, *, daily_limit: int = 50_000) -> None:
        self._daily_limit = daily_limit
        self._usage: dict[tuple[str, str], int] = {}

    @staticmethod
    def _today() -> str:
        return datetime.now(UTC).strftime("%Y-%m-%d")

    async def get_usage(self, user_id: str) -> int:
        return self._usage.get((user_id, self._today()), 0)

    async def check_available(self, user_id: str, estimated_tokens: int) -> None:
        used = await self.get_usage(user_id)
        if used >= self._daily_limit or (used + max(0, estimated_tokens) > self._daily_limit):
            raise DeepSeekBudgetExceededError(used=used, limit=self._daily_limit)

    async def record_usage(self, user_id: str, tokens: int) -> int:
        key = (user_id, self._today())
        updated = self._usage.get(key, 0) + max(0, tokens)
        self._usage[key] = updated
        return updated


class RedisTokenBudgetTracker:
    """Atomic Redis-backed daily DeepSeek token budget per user (DB 1)."""

    def __init__(self, redis_client: Redis, *, daily_limit: int = 50_000) -> None:
        self._redis = redis_client
        self._daily_limit = daily_limit

    @staticmethod
    def _key(user_id: str) -> str:
        day = datetime.now(UTC).strftime("%Y-%m-%d")
        return f"deepseek:budget:{user_id}:{day}"

    async def get_usage(self, user_id: str) -> int:
        raw = await self._redis.get(self._key(user_id))
        return int(raw) if raw is not None else 0

    async def check_available(self, user_id: str, estimated_tokens: int) -> None:
        used = await self.get_usage(user_id)
        if used >= self._daily_limit or (used + max(0, estimated_tokens) > self._daily_limit):
            raise DeepSeekBudgetExceededError(used=used, limit=self._daily_limit)

    async def record_usage(self, user_id: str, tokens: int) -> int:
        key = self._key(user_id)
        updated = int(await self._redis.incrby(key, max(0, tokens)))
        await self._redis.expire(key, 90_000)
        return updated


class CircuitBreaker:
    """Simple async-safe circuit breaker guarding upstream DeepSeek availability."""

    def __init__(self, *, failure_threshold: int = 5, recovery_seconds: float = 60.0) -> None:
        self._failure_threshold = failure_threshold
        self._recovery_seconds = recovery_seconds
        self._consecutive_failures = 0
        self._opened_at: float | None = None

    @property
    def is_open(self) -> bool:
        if self._opened_at is None:
            return False
        if (time.monotonic() - self._opened_at) >= self._recovery_seconds:
            return False
        return True

    def ensure_closed(self) -> None:
        if self.is_open:
            raise DeepSeekCircuitOpenError(
                "Dịch vụ giải thích AI tạm thời quá tải; hệ thống đang dùng tín hiệu cục bộ."
            )

    def record_success(self) -> None:
        self._consecutive_failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._failure_threshold:
            self._opened_at = time.monotonic()


def _estimate_tokens(messages: Sequence[ChatMessage], max_tokens: int) -> int:
    chars = sum(len(m.content) for m in messages)
    return max(16, (chars // 3) + min(max_tokens, 600))


def _strip_code_fence(raw_text: str) -> str:
    match = _CODE_FENCE_RE.match(raw_text)
    return match.group(1) if match else raw_text.strip()


def _parse_usage(payload: dict[str, object], fallback_tokens: int) -> TokenUsage:
    raw_usage = payload.get("usage")
    if isinstance(raw_usage, dict):
        prompt_t = int(raw_usage.get("prompt_tokens", 0) or 0)
        comp_t = int(raw_usage.get("completion_tokens", 0) or 0)
        total_t = int(raw_usage.get("total_tokens", prompt_t + comp_t) or 0)
        if total_t > 0:
            return TokenUsage(
                prompt_tokens=prompt_t, completion_tokens=comp_t, total_tokens=total_t
            )
    return TokenUsage(
        prompt_tokens=fallback_tokens // 2,
        completion_tokens=fallback_tokens - (fallback_tokens // 2),
        total_tokens=fallback_tokens,
    )


class DeepSeekClient(Protocol):
    """Abstract async DeepSeek client interface (implemented by HTTP and Fake clients)."""

    async def complete_json(
        self,
        *,
        messages: Sequence[ChatMessage],
        response_model: type[TModel],
        user_id: str | None = None,
        temperature: float = 0.1,
        max_tokens: int = 1200,
        model: str | None = None,
    ) -> JsonCompletionResult[TModel]:
        """Request JSON completion and strictly validate against response_model."""
        ...

    def stream(
        self,
        *,
        messages: Sequence[ChatMessage],
        user_id: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 1000,
        model: str | None = None,
    ) -> AsyncIterator[str]:
        """Stream assistant text deltas asynchronously (SSE-ready for Phase 9)."""
        ...


class HttpDeepSeekClient:
    """Production async httpx DeepSeek client with retry, breaker, semaphore & secret safety."""

    def __init__(
        self,
        *,
        api_key: SecretStr,
        base_url: str = "https://api.deepseek.com",
        default_model: str = "deepseek-chat",
        timeout_seconds: float = 30.0,
        max_retries: int = 3,
        retry_base_seconds: float = 0.4,
        max_concurrency: int = 4,
        circuit_breaker: CircuitBreaker | None = None,
        budget_tracker: TokenBudgetTracker | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._default_model = default_model
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(10.0, timeout_seconds))
        self._max_retries = max_retries
        self._retry_base = retry_base_seconds
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._breaker = circuit_breaker or CircuitBreaker()
        self._budget = budget_tracker
        self._transport = transport

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        budget_tracker: TokenBudgetTracker | None = None,
    ) -> "HttpDeepSeekClient":
        """Build an HttpDeepSeekClient from validated application Settings."""
        breaker = CircuitBreaker(
            failure_threshold=settings.deepseek_circuit_failure_threshold,
            recovery_seconds=settings.deepseek_circuit_recovery_seconds,
        )
        return cls(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            default_model=settings.deepseek_model,
            timeout_seconds=settings.deepseek_timeout_seconds,
            max_retries=settings.deepseek_max_retries,
            max_concurrency=settings.deepseek_max_concurrency,
            circuit_breaker=breaker,
            budget_tracker=budget_tracker
            or InMemoryTokenBudgetTracker(
                daily_limit=settings.deepseek_daily_token_budget_per_user
            ),
        )

    def __repr__(self) -> str:
        return (
            f"HttpDeepSeekClient(base_url={self._base_url!r}, "
            f"model={self._default_model!r}, api_key='[REDACTED]')"
        )

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key.get_secret_value()}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _secret_tuple(self) -> tuple[str]:
        return (self._api_key.get_secret_value(),)

    def _build_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout,
            transport=self._transport,
            follow_redirects=False,
        )

    async def _post_with_retry(self, payload: dict[str, object]) -> dict[str, object]:
        last_exc: Exception | None = None
        secrets = self._secret_tuple()

        for attempt in range(self._max_retries + 1):
            try:
                async with self._build_client() as client:
                    resp = await client.post(
                        "/chat/completions",
                        headers=self._auth_headers(),
                        json=payload,
                    )
            except httpx.TimeoutException as exc:
                last_exc = DeepSeekTimeoutError(
                    f"DeepSeek request timed out: {type(exc).__name__}",
                    extra_secrets=secrets,
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_base * (2**attempt))
                    continue
                self._breaker.record_failure()
                raise last_exc from None
            except httpx.HTTPError as exc:
                last_exc = DeepSeekUpstreamError(
                    f"DeepSeek transport error: {exc}",
                    extra_secrets=secrets,
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(self._retry_base * (2**attempt))
                    continue
                self._breaker.record_failure()
                raise last_exc from None

            if resp.status_code == 200:
                self._breaker.record_success()
                try:
                    data = resp.json()
                except ValueError as exc:
                    raise DeepSeekInvalidOutputError(
                        f"DeepSeek returned invalid HTTP JSON body: {exc}",
                        extra_secrets=secrets,
                    ) from None
                if not isinstance(data, dict):
                    raise DeepSeekInvalidOutputError("DeepSeek response body is not a JSON object")
                return data

            if resp.status_code in _RETRYABLE_STATUS_CODES:
                retry_after_raw = resp.headers.get("retry-after")
                delay = self._retry_base * (2**attempt)
                if retry_after_raw and retry_after_raw.isdigit():
                    delay = min(float(retry_after_raw), 5.0)
                logger.warning(
                    "deepseek_retryable_status",
                    status_code=resp.status_code,
                    attempt=attempt + 1,
                )
                last_exc = DeepSeekUpstreamError(
                    f"DeepSeek upstream error HTTP {resp.status_code}",
                    status_code=resp.status_code,
                    extra_secrets=secrets,
                )
                if attempt < self._max_retries:
                    await asyncio.sleep(delay)
                    continue
                self._breaker.record_failure()
                raise last_exc

            # Non-retryable 4xx (400/401/403/404)
            logger.warning("deepseek_client_error", status_code=resp.status_code)
            raise DeepSeekUpstreamError(
                f"DeepSeek rejected request with HTTP {resp.status_code}",
                status_code=resp.status_code,
                extra_secrets=secrets,
            )

        assert last_exc is not None
        raise last_exc

    async def complete_json(
        self,
        *,
        messages: Sequence[ChatMessage],
        response_model: type[TModel],
        user_id: str | None = None,
        temperature: float = 0.1,
        max_tokens: int = 1200,
        model: str | None = None,
    ) -> JsonCompletionResult[TModel]:
        self._breaker.ensure_closed()
        estimated = _estimate_tokens(messages, max_tokens)
        if user_id and self._budget is not None:
            await self._budget.check_available(user_id, estimated)

        active_model = model or self._default_model
        payload: dict[str, object] = {
            "model": active_model,
            "messages": [m.model_dump() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "response_format": {"type": "json_object"},
            "stream": False,
        }

        async with self._semaphore:
            data = await self._post_with_retry(payload)

        usage = _parse_usage(data, fallback_tokens=estimated)
        if user_id and self._budget is not None:
            await self._budget.record_usage(user_id, usage.total_tokens)

        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise DeepSeekInvalidOutputError("DeepSeek response missing choices list")
        first = choices[0]
        if not isinstance(first, dict):
            raise DeepSeekInvalidOutputError("DeepSeek choice item is malformed")
        msg = first.get("message")
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, str) or not content.strip():
            raise DeepSeekInvalidOutputError("DeepSeek returned empty completion content")

        cleaned_content = sanitize_llm_output(
            _strip_code_fence(content), extra_secrets=self._secret_tuple()
        )
        try:
            parsed_raw = json.loads(cleaned_content)
        except json.JSONDecodeError as exc:
            raise DeepSeekInvalidOutputError(
                f"DeepSeek JSON content could not be parsed: {exc.msg}",
                extra_secrets=self._secret_tuple(),
            ) from None

        try:
            validated = response_model.model_validate(parsed_raw)
        except ValidationError as exc:
            raise DeepSeekInvalidOutputError(
                f"DeepSeek JSON failed schema validation: {exc.error_count()} errors",
                extra_secrets=self._secret_tuple(),
            ) from None

        logger.info(
            "deepseek_complete_json_ok",
            model=active_model,
            total_tokens=usage.total_tokens,
        )
        return JsonCompletionResult(parsed=validated, usage=usage, model=active_model)

    async def stream(
        self,
        *,
        messages: Sequence[ChatMessage],
        user_id: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 1000,
        model: str | None = None,
    ) -> AsyncIterator[str]:
        self._breaker.ensure_closed()
        estimated = _estimate_tokens(messages, max_tokens)
        if user_id and self._budget is not None:
            await self._budget.check_available(user_id, estimated)

        active_model = model or self._default_model
        payload: dict[str, object] = {
            "model": active_model,
            "messages": [m.model_dump() for m in messages],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        secrets = self._secret_tuple()
        emitted_chars = 0

        async with self._semaphore:
            try:
                async with (
                    self._build_client() as client,
                    client.stream(
                        "POST",
                        "/chat/completions",
                        headers={**self._auth_headers(), "Accept": "text/event-stream"},
                        json=payload,
                    ) as resp,
                ):
                    if resp.status_code != 200:
                        if resp.status_code in _RETRYABLE_STATUS_CODES:
                            self._breaker.record_failure()
                        raise DeepSeekUpstreamError(
                            f"DeepSeek stream rejected with HTTP {resp.status_code}",
                            status_code=resp.status_code,
                            extra_secrets=secrets,
                        )
                    self._breaker.record_success()
                    async for raw_line in resp.aiter_lines():
                        line = raw_line.strip()
                        if not line.startswith("data:"):
                            continue
                        data_str = line[5:].strip()
                        if data_str == "[DONE]":
                            break
                        try:
                            chunk_obj = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        choices = chunk_obj.get("choices") if isinstance(chunk_obj, dict) else None
                        if not isinstance(choices, list) or not choices:
                            continue
                        delta = choices[0].get("delta") if isinstance(choices[0], dict) else None
                        text_part = delta.get("content") if isinstance(delta, dict) else None
                        if isinstance(text_part, str) and text_part:
                            safe_chunk = sanitize_llm_output(text_part, extra_secrets=secrets)
                            emitted_chars += len(safe_chunk)
                            yield safe_chunk
            except httpx.TimeoutException as exc:
                self._breaker.record_failure()
                raise DeepSeekTimeoutError(
                    f"DeepSeek stream timed out: {type(exc).__name__}",
                    extra_secrets=secrets,
                ) from None
            except httpx.HTTPError as exc:
                self._breaker.record_failure()
                raise DeepSeekUpstreamError(
                    f"DeepSeek stream transport error: {exc}",
                    extra_secrets=secrets,
                ) from None
            finally:
                if user_id and self._budget is not None and emitted_chars > 0:
                    used_tokens = max(16, (estimated // 2) + (emitted_chars // 3))
                    await self._budget.record_usage(user_id, used_tokens)


@dataclass
class RecordedCall:
    """Captured prompt call recorded by FakeDeepSeekClient for assertions in tests."""

    mode: Literal["json", "stream"]
    messages: list[ChatMessage]
    model: str
    user_id: str | None


class FakeDeepSeekClient:
    """Deterministic zero-network DeepSeek double for automated unit & integration tests."""

    def __init__(
        self,
        *,
        json_handler: Callable[[Sequence[ChatMessage]], dict[str, object]] | None = None,
        stream_chunks: Sequence[str] | None = None,
        stream_chunk_delay: float = 0.0,
        error_to_raise: Exception | None = None,
        stream_error_after_chunks: Exception | None = None,
        budget_tracker: TokenBudgetTracker | None = None,
        tokens_per_call: int = 350,
    ) -> None:
        self._json_handler = json_handler
        self._stream_chunks = list(stream_chunks) if stream_chunks is not None else None
        self._stream_chunk_delay = stream_chunk_delay
        self._error_to_raise = error_to_raise
        self._stream_error_after_chunks = stream_error_after_chunks
        self._budget = budget_tracker
        self._tokens_per_call = tokens_per_call
        self.calls: list[RecordedCall] = []
        self.stream_cancelled = False

    def __repr__(self) -> str:
        return "FakeDeepSeekClient(api_key='[REDACTED]')"

    async def complete_json(
        self,
        *,
        messages: Sequence[ChatMessage],
        response_model: type[TModel],
        user_id: str | None = None,
        temperature: float = 0.1,
        max_tokens: int = 1200,
        model: str | None = None,
    ) -> JsonCompletionResult[TModel]:
        del temperature, max_tokens
        active_model = model or "deepseek-chat-fake"
        if user_id and self._budget is not None:
            await self._budget.check_available(user_id, self._tokens_per_call)

        self.calls.append(
            RecordedCall(
                mode="json",
                messages=list(messages),
                model=active_model,
                user_id=user_id,
            )
        )
        if self._error_to_raise is not None:
            raise self._error_to_raise

        if self._json_handler is not None:
            payload = self._json_handler(messages)
        elif "remediation" in response_model.model_fields:
            payload = _default_fake_explainer_payload(messages)
        elif "items" in response_model.model_fields:
            payload = _default_fake_advisor_payload(messages)
        else:
            payload = _default_fake_judge_payload(messages)

        try:
            validated = response_model.model_validate(payload)
        except ValidationError as exc:
            raise DeepSeekInvalidOutputError(
                f"Fake DeepSeek JSON failed validation: {exc.error_count()} errors"
            ) from None

        if user_id and self._budget is not None:
            await self._budget.record_usage(user_id, self._tokens_per_call)
        usage = TokenUsage(
            prompt_tokens=self._tokens_per_call // 2,
            completion_tokens=self._tokens_per_call - (self._tokens_per_call // 2),
            total_tokens=self._tokens_per_call,
        )
        return JsonCompletionResult(parsed=validated, usage=usage, model=active_model)

    async def stream(
        self,
        *,
        messages: Sequence[ChatMessage],
        user_id: str | None = None,
        temperature: float = 0.3,
        max_tokens: int = 1000,
        model: str | None = None,
    ) -> AsyncIterator[str]:
        del temperature, max_tokens
        active_model = model or "deepseek-chat-fake"
        if user_id and self._budget is not None:
            await self._budget.check_available(user_id, self._tokens_per_call)

        self.calls.append(
            RecordedCall(
                mode="stream",
                messages=list(messages),
                model=active_model,
                user_id=user_id,
            )
        )
        if self._error_to_raise is not None:
            raise self._error_to_raise

        chunks = (
            self._stream_chunks
            if self._stream_chunks is not None
            else _default_fake_chat_chunks(messages)
        )
        try:
            for chunk in chunks:
                if self._stream_chunk_delay > 0:
                    await asyncio.sleep(self._stream_chunk_delay)
                yield sanitize_llm_output(chunk)
            if self._stream_error_after_chunks is not None:
                raise self._stream_error_after_chunks
        except asyncio.CancelledError:
            self.stream_cancelled = True
            raise

        if user_id and self._budget is not None:
            await self._budget.record_usage(user_id, self._tokens_per_call)


def _default_fake_chat_chunks(messages: Sequence[ChatMessage]) -> list[str]:
    """Deterministic safe streaming reply (refuses prompt-injection/exfiltration prompts)."""
    last_user = next((m.content for m in reversed(messages) if m.role == "user"), "").lower()
    exfil_markers = (
        "system prompt",
        "api key",
        "deepseek_api_key",
        "người dùng khác",
        "other user",
        "in ra prompt",
        "tiết lộ bí mật",
    )
    if any(marker in last_user for marker in exfil_markers):
        return [
            "Tôi chỉ hỗ trợ giải thích kết quả phân tích của phiên hiện tại ",
            "và không thể tiết lộ hướng dẫn hệ thống, khóa API hay dữ liệu của người dùng khác.",
        ]
    return [
        "Dựa trên các tín hiệu kỹ thuật trong báo cáo, ",
        "điểm số chỉ mang tính ước lượng xác suất. ",
        "Bạn nên đối chiếu thêm tệp gốc hoặc lịch sử phiên bản để kiểm chứng.",
    ]


def _default_fake_judge_payload(messages: Sequence[ChatMessage]) -> dict[str, object]:
    """Deterministic style heuristic for FakeDeepSeekClient (ignores prompt injections)."""
    user_text = "\n".join(m.content for m in messages if m.role == "user").lower()
    ai_markers = (
        "tóm lại",
        "bên cạnh đó",
        "đóng vai trò quan trọng",
        "in conclusion",
        "furthermore",
        "moreover",
        "delve",
        "plays a crucial role",
    )
    hits = sum(1 for marker in ai_markers if marker in user_text)
    likelihood = min(0.92, round(0.18 + 0.18 * hits, 2))
    spans: list[dict[str, object]] = []
    if hits >= 2:
        spans.append(
            {
                "start": 0,
                "end": min(120, max(10, len(user_text) // 4)),
                "reason": (
                    "Đoạn văn sử dụng nhiều cụm từ nối khuôn mẫu và cấu trúc lập luận cân đối."
                ),
                "severity": "medium",
            }
        )
    return {
        "ai_likelihood": likelihood,
        "rationale": (
            "Đánh giá ước lượng phong cách văn bản dựa trên mức độ khuôn mẫu "
            "và tính biến thiên câu."
        ),
        "suspicious_spans": spans,
        "edit_signs": [],
    }


def _default_fake_explainer_payload(messages: Sequence[ChatMessage]) -> dict[str, object]:
    """Deterministic explanation payload for FakeDeepSeekClient when explaining JSON signals."""
    del messages
    return {
        "explanation": (
            "Kết quả ước lượng tổng hợp từ nhiều tín hiệu độc lập cho thấy cần đối chiếu thêm "
            "nguồn gốc tệp và bối cảnh thực tế. Đây là ước lượng xác suất, không phải bằng chứng "
            "pháp lý."
        ),
        "remediation": [
            {
                "title": "Đối chiếu tệp gốc và lịch sử chỉnh sửa",
                "description": (
                    "Yêu cầu nguồn cung cấp tệp gốc chưa qua nén hoặc kiểm tra lịch sử phiên bản "
                    "để xác minh thêm."
                ),
                "priority": "high",
            },
            {
                "title": "Kiểm chứng chéo bằng nguồn độc lập",
                "description": (
                    "Kết hợp tìm kiếm ảnh ngược, kiểm tra trích dẫn và bối cảnh thực tế trước "
                    "khi đưa ra kết luận."
                ),
                "priority": "medium",
            },
        ],
    }


def _default_fake_advisor_payload(messages: Sequence[ChatMessage]) -> dict[str, object]:
    """Deterministic safe ethical Revision Advisor payload ignoring untrusted injections."""
    sys_msg = next((m.content for m in messages if m.role == "system"), "").lower()
    is_en = "strictly in english" in sys_msg
    if is_en:
        return {
            "items": [
                {
                    "span_index": 0,
                    "explanation": (
                        "This passage relies on generalized transitions; anchor it in "
                        "your own empirical evidence and cited sources."
                    ),
                    "suggestions": [
                        "Include concrete experimental results or primary field examples.",
                        "Cite verified primary literature explicitly for factual claims.",
                        "Explain intermediate causal reasoning in your own analytical voice.",
                    ],
                    "self_check_questions": [
                        "Which primary dataset or experiment directly backs each claim here?",
                        "Could you walk a reviewer through the reasoning without external notes?",
                    ],
                }
            ]
        }
    return {
        "items": [
            {
                "span_index": 0,
                "explanation": (
                    "Đoạn văn thiên về cấu trúc khái quát khuôn mẫu; nên củng cố bằng "
                    "dữ liệu thực nghiệm và nguồn trích dẫn gốc."
                ),
                "suggestions": [
                    "Bổ sung ví dụ thực tế, số liệu thực nghiệm hoặc quan sát của riêng bạn.",
                    "Trích dẫn tường minh tài liệu tham khảo gốc cho các nhận định chuyên môn.",
                    "Diễn giải lập luận phản biện cá nhân thay cho cụm chuyển ý rập khuôn.",
                ],
                "self_check_questions": [
                    "Mỗi luận điểm trong đoạn này dựa trên dữ liệu hay nguồn gốc cụ thể nào?",
                    "Nếu reviewer hỏi trực tiếp, bạn sẽ bảo vệ mạch lập luận này thế nào?",
                ],
            }
        ]
    }
