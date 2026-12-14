"""Owner-scoped explanation chatbot service (HTTP-agnostic, delegates SQL to repositories)."""

import asyncio
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from typing import cast

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import get_current_locale, normalize_locale
from app.core.policy import AccessScope
from app.core.rate_limit import AuthRateLimiter
from app.forensics.base import sanitize_text
from app.models.analysis import Analysis, AnalysisSignal
from app.models.chat import ChatMessage as ChatMessageModel
from app.models.chat import ChatSession
from app.models.user import User
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.chat_repository import ChatRepository
from app.repositories.similarity_repository import SimilarityRepository
from app.schemas.chat import (
    ChatMessageOut,
    ChatSessionDetail,
    CreateChatSessionRequest,
    SendChatMessageRequest,
)
from app.services.deepseek import (
    ChatMessage,
    DeepSeekBudgetExceededError,
    DeepSeekCircuitOpenError,
    DeepSeekClient,
    DeepSeekError,
    DeepSeekTimeoutError,
    TokenBudgetTracker,
)
from app.services.prompt_guard import (
    build_chat_system_prompt,
    generate_nonce,
    neutralize_untrusted_text,
    sanitize_llm_output,
    wrap_untrusted_content,
)

logger = structlog.get_logger(__name__)

SSE_HEARTBEAT = ": heartbeat\n\n"
_NOT_FOUND_MSG = "Không tìm thấy tài nguyên."
_MAX_ASSISTANT_CHARS = 16_000
_ESTIMATED_CHAT_PREFLIGHT_TOKENS = 400

_ACQUIRE_STREAM_LUA = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local cur = tonumber(redis.call('GET', key) or '0')
if cur >= limit then
    return 0
end
local nxt = redis.call('INCR', key)
redis.call('EXPIRE', key, ttl)
return nxt
"""

_RELEASE_STREAM_LUA = """
local key = KEYS[1]
local cur = tonumber(redis.call('GET', key) or '0')
if cur <= 1 then
    redis.call('DEL', key)
    return 0
end
return redis.call('DECR', key)
"""


def format_sse_event(event_name: str, payload: dict[str, object]) -> str:
    """Format a single Server-Sent Event frame with JSON data."""
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return f"event: {event_name}\ndata: {encoded}\n\n"


class ConcurrentStreamLimiter:
    """Atomic Redis counter capping concurrent SSE streams per user."""

    def __init__(self, redis_client: Redis, *, max_concurrent: int = 2, ttl_seconds: int = 180):
        self._redis = redis_client
        self._max_concurrent = max_concurrent
        self._ttl_seconds = ttl_seconds

    @staticmethod
    def _key(user_id: uuid.UUID) -> str:
        return f"chat:streams:{user_id}"

    async def acquire(self, user_id: uuid.UUID) -> bool:
        raw = self._redis.eval(
            _ACQUIRE_STREAM_LUA,
            1,
            self._key(user_id),
            str(self._max_concurrent),
            str(self._ttl_seconds),
        )
        result = int(await cast(Awaitable[int], raw))
        return result > 0

    async def release(self, user_id: uuid.UUID) -> None:
        raw = self._redis.eval(_RELEASE_STREAM_LUA, 1, self._key(user_id))
        await cast(Awaitable[int], raw)


def build_analysis_context_summary(
    analysis: Analysis, signals: Sequence[AnalysisSignal]
) -> dict[str, object]:
    """Extract ONLY safe structured AI analysis metadata (zero S3 keys, paths, or manipulation)."""
    signal_items: list[dict[str, object]] = []
    for sig in signals[:16]:
        signal_items.append(
            {
                "signal_name": sig.signal_name,
                "target_axis": sig.target_axis,
                "status": sig.status,
                "value": float(sig.value) if sig.value is not None else None,
                "effective_weight": float(sig.effective_weight),
                "evidence": sanitize_text(sig.evidence, max_len=240),
            }
        )

    safe_spans: list[dict[str, object]] = []
    for span in (analysis.suspicious_spans or [])[:8]:
        if isinstance(span, dict):
            safe_spans.append(
                {
                    "start": int(str(span.get("start", 0))),
                    "end": int(str(span.get("end", 0))),
                    "reason": sanitize_text(span.get("reason", ""), max_len=240),
                    "severity": sanitize_text(span.get("severity", "medium"), max_len=16),
                }
            )

    return {
        "algorithm_version": analysis.algorithm_version,
        "ai_probability": float(analysis.ai_probability)
        if analysis.ai_probability is not None
        else None,
        "confidence": float(analysis.confidence) if analysis.confidence is not None else None,
        "verdict_level": analysis.verdict_level,
        "explanation": sanitize_text(analysis.explanation or "", max_len=900),
        "limitations": [sanitize_text(item, max_len=220) for item in (analysis.limitations or [])][
            :6
        ],
        "signals": signal_items,
        "suspicious_spans": safe_spans,
    }


def build_chat_prompt_messages(
    *,
    analysis_summary: dict[str, object],
    history: Sequence[tuple[str, str]],
    user_question: str,
    history_max_tokens: int = 2400,
    output_language: str = "vi",
) -> tuple[list[ChatMessage], str]:
    """Build nonce-hardened prompt messages with trimmed history and wrapped untrusted data."""
    lang = normalize_locale(output_language)
    nonce = generate_nonce()
    system_prompt = build_chat_system_prompt(nonce, output_language=lang)

    summary_json = json.dumps(analysis_summary, ensure_ascii=False)
    wrapped_summary = wrap_untrusted_content(
        summary_json, max_chars=8_000, nonce=nonce, output_language=lang
    )

    max_history_chars = max(300, history_max_tokens * 3)
    kept_rev: list[ChatMessage] = []
    used_chars = 0
    for role, raw_content in reversed(history):
        if role not in ("user", "assistant"):
            continue
        safe_turn, _ = neutralize_untrusted_text(raw_content, max_chars=1500)
        if not safe_turn:
            continue
        if used_chars + len(safe_turn) > max_history_chars and kept_rev:
            break
        used_chars += len(safe_turn)
        typed_role = "user" if role == "user" else "assistant"
        kept_rev.append(ChatMessage(role=typed_role, content=safe_turn))

    wrapped_question = wrap_untrusted_content(
        user_question, max_chars=2_000, nonce=nonce, output_language=lang
    )
    summary_prefix = (
        "Analysis result summary bound to this session:"
        if lang == "en"
        else "Tóm tắt kết quả phân tích gắn với phiên này:"
    )
    messages: list[ChatMessage] = [
        ChatMessage(role="system", content=system_prompt),
        ChatMessage(
            role="user",
            content=f"{summary_prefix}\n{wrapped_summary.wrapped_text}",
        ),
        *reversed(kept_rev),
        ChatMessage(role="user", content=wrapped_question.wrapped_text),
    ]
    return messages, nonce


@dataclass(frozen=True, slots=True)
class PreparedChatStream:
    """Validated context handed to the SSE generator after all pre-flight checks succeed."""

    session_id: uuid.UUID
    owner_id: uuid.UUID
    prompt_messages: list[ChatMessage]
    nonce: str
    output_language: str = "vi"


class _StreamDoneSentinel:
    pass


_STREAM_DONE = _StreamDoneSentinel()


class ChatService:
    """HTTP-agnostic owner-scoped explanation chat service with cancellable SSE streaming."""

    def __init__(
        self,
        *,
        settings: Settings,
        rate_limiter: AuthRateLimiter,
        stream_limiter: ConcurrentStreamLimiter,
        deepseek_client: DeepSeekClient,
        budget_tracker: TokenBudgetTracker | None = None,
        chat_repo: ChatRepository | None = None,
        analysis_repo: AnalysisRepository | None = None,
    ) -> None:
        self._settings = settings
        self._rate_limiter = rate_limiter
        self._stream_limiter = stream_limiter
        self._deepseek = deepseek_client
        self._budget = budget_tracker
        self._chats = chat_repo or ChatRepository()
        self._analyses = analysis_repo or AnalysisRepository()

    async def _enforce_rate_limit(
        self,
        *,
        namespace: str,
        user_id: uuid.UUID,
        limit: int,
        window_seconds: int,
    ) -> None:
        res = await self._rate_limiter.check_rate_limit(
            namespace=namespace,
            identifier=str(user_id),
            limit=limit,
            window_seconds=window_seconds,
        )
        if not res.allowed:
            raise AppError(
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Bạn gửi yêu cầu quá nhanh, vui lòng thử lại sau ít phút.",
                headers={"Retry-After": str(res.retry_after_seconds)},
            )

    async def _get_owned_session(
        self,
        session: AsyncSession,
        *,
        session_id: uuid.UUID,
        owner_id: uuid.UUID,
        for_update: bool = False,
    ) -> ChatSession:
        row = await self._chats.get_session_scoped(
            session, session_id=session_id, owner_id=owner_id, for_update=for_update
        )
        if row is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        return row

    async def create_session(
        self,
        session: AsyncSession,
        *,
        user: User,
        payload: CreateChatSessionRequest,
    ) -> ChatSession:
        """Open a new chat session bound to an owned completed analysis (IDOR -> 404)."""
        await self._enforce_rate_limit(
            namespace="chat_session_create",
            user_id=user.id,
            limit=self._settings.chat_session_rate_limit,
            window_seconds=self._settings.chat_session_window_seconds,
        )
        analysis = await self._analyses.get_accessible_analysis(
            session,
            analysis_id=payload.analysis_id,
            scope=AccessScope(actor_id=user.id, system_role=user.system_role),  # type: ignore[arg-type]
        )
        if analysis is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )
        if analysis.status != "done":
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="BAD_REQUEST",
                message="Chỉ có thể hỏi đáp sau khi phiên phân tích đã hoàn tất.",
            )

        clean_title = sanitize_text(payload.title or "Hỏi đáp kết quả", max_len=120) or "Hỏi đáp"
        chat_session = ChatSession(
            owner_id=user.id,
            analysis_id=analysis.id,
            title=clean_title,
            message_count=0,
        )
        return await self._chats.add_session(session, chat_session)

    async def get_session(
        self,
        session: AsyncSession,
        *,
        user: User,
        session_id: uuid.UUID,
    ) -> ChatSessionDetail:
        """Fetch an owned chat session and its ordered message history (IDOR -> 404)."""
        await self._enforce_rate_limit(
            namespace="chat_session_get",
            user_id=user.id,
            limit=60,
            window_seconds=60,
        )
        chat_session = await self._get_owned_session(
            session, session_id=session_id, owner_id=user.id
        )
        messages = await self._chats.list_messages_scoped(
            session, session_id=chat_session.id, owner_id=user.id
        )
        return ChatSessionDetail(
            id=chat_session.id,
            analysis_id=chat_session.analysis_id,
            title=chat_session.title,
            message_count=chat_session.message_count,
            created_at=chat_session.created_at,
            updated_at=chat_session.updated_at,
            messages=[ChatMessageOut.model_validate(m) for m in messages],
        )

    async def delete_session(
        self,
        session: AsyncSession,
        *,
        user: User,
        session_id: uuid.UUID,
    ) -> None:
        """Delete an owned chat session and cascade its messages (IDOR -> 404)."""
        chat_session = await self._get_owned_session(
            session, session_id=session_id, owner_id=user.id, for_update=True
        )
        await self._chats.delete_session(session, chat_session)

    async def prepare_message_stream(
        self,
        session: AsyncSession,
        *,
        user: User,
        session_id: uuid.UUID,
        payload: SendChatMessageRequest,
    ) -> PreparedChatStream:
        """Run pre-flight authz/rate/budget/concurrency checks and persist user message."""
        await self._enforce_rate_limit(
            namespace="chat_messages",
            user_id=user.id,
            limit=self._settings.chat_message_rate_limit,
            window_seconds=self._settings.chat_message_window_seconds,
        )
        chat_session = await self._get_owned_session(
            session, session_id=session_id, owner_id=user.id, for_update=True
        )
        analysis = await self._analyses.get_accessible_analysis(
            session,
            analysis_id=chat_session.analysis_id,
            scope=AccessScope(actor_id=user.id, system_role=user.system_role),  # type: ignore[arg-type]
        )
        if analysis is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )

        if self._budget is not None:
            try:
                await self._budget.check_available(str(user.id), _ESTIMATED_CHAT_PREFLIGHT_TOKENS)
            except DeepSeekBudgetExceededError as exc:
                raise AppError(
                    status_code=HTTPStatus.FORBIDDEN,
                    code="TOKEN_BUDGET_EXCEEDED",
                    message=str(exc),
                ) from None

        acquired = await self._stream_limiter.acquire(user.id)
        if not acquired:
            raise AppError(
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message=(
                    "Bạn đang có quá nhiều phiên trả lời song song. "
                    "Vui lòng đợi phản hồi hiện tại hoàn tất."
                ),
                headers={"Retry-After": "5"},
            )

        try:
            signals = await self._analyses.list_signals_for_analysis_checked(
                session, analysis_id=analysis.id
            )
            hist_rows = await self._chats.list_messages_scoped(
                session, session_id=chat_session.id, owner_id=user.id
            )
            history_pairs = [(row.role, row.content) for row in hist_rows]

            user_msg = ChatMessageModel(
                owner_id=user.id,
                session_id=chat_session.id,
                role="user",
                content=payload.content,
                truncated=False,
                token_count=max(1, len(payload.content) // 3),
            )
            await self._chats.add_message(session, user_msg)
            chat_session.message_count += 1
            chat_session.updated_at = datetime.now(UTC)
        except Exception:
            await self._stream_limiter.release(user.id)
            raise

        lang = normalize_locale(get_current_locale())
        summary = build_analysis_context_summary(analysis, signals)
        if analysis.document_version_id is not None:
            sim_res = await SimilarityRepository().get_latest_completed_for_version_system(
                session, version_id=analysis.document_version_id
            )
            if sim_res is not None and sim_res.similarity_score is not None:
                summary["similarity_score"] = round(float(sim_res.similarity_score), 2)
                summary["similarity_axis_note"] = (
                    "Separate text/image matching metric; never blend with AI score."
                )
        prompt_messages, nonce = build_chat_prompt_messages(
            analysis_summary=summary,
            history=history_pairs,
            user_question=payload.content,
            history_max_tokens=self._settings.chat_history_max_tokens,
            output_language=lang,
        )
        return PreparedChatStream(
            session_id=chat_session.id,
            owner_id=user.id,
            prompt_messages=prompt_messages,
            nonce=nonce,
            output_language=lang,
        )

    async def release_stream_slot(self, owner_id: uuid.UUID) -> None:
        """Release acquired concurrent stream slot if commit fails before streaming starts."""
        await self._stream_limiter.release(owner_id)

    async def _persist_assistant_message(
        self,
        session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]],
        *,
        owner_id: uuid.UUID,
        session_id: uuid.UUID,
        content: str,
        truncated: bool,
    ) -> tuple[uuid.UUID, int]:
        token_est = max(1, len(content) // 3)
        async with session_factory() as db_session:
            msg = ChatMessageModel(
                owner_id=owner_id,
                session_id=session_id,
                role="assistant",
                content=content,
                truncated=truncated,
                token_count=token_est,
            )
            await self._chats.add_message(db_session, msg)
            chat_sess = await self._chats.get_session_scoped(
                db_session, session_id=session_id, owner_id=owner_id, for_update=True
            )
            if chat_sess is not None:
                chat_sess.message_count += 1
                chat_sess.updated_at = datetime.now(UTC)
            await db_session.commit()
            return msg.id, token_est

    async def stream_assistant_reply(
        self,
        prepared: PreparedChatStream,
        *,
        is_disconnected: Callable[[], Awaitable[bool]],
        session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]],
    ) -> AsyncIterator[str]:
        """Relay DeepSeek deltas as SSE events with heartbeats, disconnect cancel & truncation."""
        queue: asyncio.Queue[str | Exception | _StreamDoneSentinel] = asyncio.Queue(maxsize=64)
        secrets_to_mask = self._settings.secret_values()

        async def _producer() -> None:
            try:
                async for delta in self._deepseek.stream(
                    messages=prepared.prompt_messages,
                    user_id=str(prepared.owner_id),
                    temperature=0.3,
                    max_tokens=1000,
                ):
                    await queue.put(delta)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await queue.put(exc)
            else:
                await queue.put(_STREAM_DONE)

        producer_task = asyncio.create_task(_producer())

        async def _stop_producer() -> None:
            if not producer_task.done():
                producer_task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await producer_task

        collected: list[str] = []
        collected_len = 0
        truncated = False
        persisted = False
        deadline = time.monotonic() + self._settings.chat_stream_max_duration_seconds
        hb_interval = self._settings.chat_heartbeat_interval_seconds

        try:
            while True:
                if await is_disconnected():
                    truncated = True
                    break

                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    truncated = True
                    break

                try:
                    item = await asyncio.wait_for(queue.get(), timeout=min(hb_interval, remaining))
                except TimeoutError:
                    if await is_disconnected():
                        truncated = True
                        break
                    if time.monotonic() >= deadline:
                        truncated = True
                        break
                    yield SSE_HEARTBEAT
                    continue

                if isinstance(item, _StreamDoneSentinel):
                    break

                if isinstance(item, Exception):
                    truncated = True
                    await _stop_producer()
                    if collected:
                        await self._persist_assistant_message(
                            session_factory,
                            owner_id=prepared.owner_id,
                            session_id=prepared.session_id,
                            content="".join(collected),
                            truncated=True,
                        )
                        persisted = True
                    code, msg = _map_stream_error(item, output_language=prepared.output_language)
                    logger.warning(
                        "chat_stream_upstream_error",
                        session_id=str(prepared.session_id),
                        error_code=code,
                        error_type=type(item).__name__,
                    )
                    yield format_sse_event("error", {"code": code, "message": msg})
                    return

                safe_delta = sanitize_llm_output(item, extra_secrets=secrets_to_mask)
                if not safe_delta:
                    continue
                if collected_len + len(safe_delta) > _MAX_ASSISTANT_CHARS:
                    remaining_chars = _MAX_ASSISTANT_CHARS - collected_len
                    if remaining_chars > 0:
                        safe_delta = safe_delta[:remaining_chars]
                        collected.append(safe_delta)
                        yield format_sse_event("token", {"delta": safe_delta})
                    truncated = True
                    break

                collected.append(safe_delta)
                collected_len += len(safe_delta)
                yield format_sse_event("token", {"delta": safe_delta})

            if truncated:
                await _stop_producer()

            final_text = "".join(collected).strip()
            if final_text:
                msg_id, token_count = await self._persist_assistant_message(
                    session_factory,
                    owner_id=prepared.owner_id,
                    session_id=prepared.session_id,
                    content=final_text,
                    truncated=truncated,
                )
                persisted = True
                if not await is_disconnected():
                    yield format_sse_event(
                        "done",
                        {
                            "message_id": str(msg_id),
                            "truncated": truncated,
                            "token_count": token_count,
                        },
                    )
            elif not await is_disconnected():
                empty_msg = (
                    "Assistant did not receive a reply; please try again shortly."
                    if prepared.output_language == "en"
                    else "Trợ lý chưa nhận được phản hồi, vui lòng thử lại sau ít phút."
                )
                yield format_sse_event(
                    "error",
                    {
                        "code": "UPSTREAM_UNAVAILABLE",
                        "message": empty_msg,
                    },
                )
        except (asyncio.CancelledError, GeneratorExit):
            truncated = True
            raise
        finally:
            await _stop_producer()

            if not persisted and collected:
                with suppress(Exception):
                    await self._persist_assistant_message(
                        session_factory,
                        owner_id=prepared.owner_id,
                        session_id=prepared.session_id,
                        content="".join(collected).strip(),
                        truncated=True,
                    )
            with suppress(Exception):
                await self._stream_limiter.release(prepared.owner_id)


def _map_stream_error(exc: Exception, *, output_language: str = "vi") -> tuple[str, str]:
    lang = normalize_locale(output_language)
    if isinstance(exc, DeepSeekBudgetExceededError):
        return "TOKEN_BUDGET_EXCEEDED", str(exc)
    if isinstance(exc, DeepSeekTimeoutError | DeepSeekCircuitOpenError | DeepSeekError):
        return (
            "UPSTREAM_UNAVAILABLE",
            (
                "Assistant is temporarily busy or overloaded; please try again shortly."
                if lang == "en"
                else "Trợ lý tạm thời bận hoặc quá tải, vui lòng thử lại sau ít phút."
            ),
        )
    return (
        "UPSTREAM_UNAVAILABLE",
        (
            "Assistant encountered a temporary connection issue; please try again shortly."
            if lang == "en"
            else "Trợ lý tạm thời gặp sự cố kết nối, vui lòng thử lại sau."
        ),
    )
