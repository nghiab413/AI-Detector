"""Layer 2: Authenticated Realtime SSE Controller (`/api/v1/events/stream`)."""

from datetime import datetime
from http import HTTPStatus

from fastapi import Request
from fastapi.responses import StreamingResponse

from app.core.config import Settings
from app.core.exceptions import AppError
from app.models.user import User
from app.services.realtime import RealtimePublisher, SseConnectionLimiter

_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class EventsController:
    """Enforce header-only auth, concurrent SSE slot limit & Redis Stream replay."""

    def __init__(
        self,
        *,
        settings: Settings,
        publisher: RealtimePublisher,
        limiter: SseConnectionLimiter,
    ) -> None:
        self._settings = settings
        self._publisher = publisher
        self._limiter = limiter

    async def stream_events(self, *, user: User, request: Request) -> StreamingResponse:
        """Open user-scoped SSE stream (`Last-Event-ID` replay, heartbeat, JWT expiry guard)."""
        if "token" in request.query_params or "access_token" in request.query_params:
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="AUTH_TOKEN_INVALID",
                message="Không được phép truyền token qua query string.",
                message_key="AUTH_TOKEN_INVALID",
            )

        conn_id = await self._limiter.acquire(user.id)
        if conn_id is None:
            raise AppError(
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                code="SSE_TOO_MANY_CONNECTIONS",
                message="Quá nhiều kết nối realtime đồng thời cho tài khoản này.",
                message_key="SSE_TOO_MANY_CONNECTIONS",
            )

        last_event_id = request.headers.get("Last-Event-ID")
        token_expires_at: datetime | None = getattr(request.state, "token_expires_at", None)
        return StreamingResponse(
            self._publisher.stream_user_sse(
                user_id=user.id,
                last_event_id=last_event_id,
                token_expires_at=token_expires_at,
                heartbeat_seconds=self._settings.sse_heartbeat_interval_seconds,
                max_duration_seconds=self._settings.sse_max_duration_seconds,
                is_disconnected=request.is_disconnected,
                limiter=self._limiter,
                conn_id=conn_id,
            ),
            media_type="text/event-stream; charset=utf-8",
            headers=_SSE_HEADERS,
        )
