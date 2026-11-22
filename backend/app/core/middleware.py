"""HTTP middleware for request-id, body size limits, timeouts, and structured access logs."""

import asyncio
import re
import time
import uuid

import structlog
from fastapi import FastAPI, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import ASGIApp

from app.core.config import Settings
from app.schemas.common import ErrorBody, ErrorResponse

logger = structlog.get_logger(__name__)

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{8,64}$")


def _build_middleware_error(
    *,
    request: Request,
    status_code: int,
    code: str,
    message: str,
) -> JSONResponse:
    rid = str(getattr(request.state, "request_id", "unknown"))
    body = ErrorResponse(error=ErrorBody(code=code, message=message, request_id=rid))
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(exclude_none=True),
        headers={"X-Request-ID": rid},
    )


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Attach a correlation X-Request-ID and emit privacy-safe request logs."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming = request.headers.get("X-Request-ID", "")
        request_id = incoming if _SAFE_REQUEST_ID_RE.match(incoming) else f"req_{uuid.uuid4().hex}"
        request.state.request_id = request_id

        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        started = time.perf_counter()

        try:
            response = await call_next(request)
        finally:
            structlog.contextvars.clear_contextvars()

        duration_ms = round((time.perf_counter() - started) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        logger.info(
            "http_request",
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )
        return response


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    """Reject requests whose body exceeds the configured byte limit."""

    def __init__(self, app: ASGIApp, *, max_body_bytes: int) -> None:
        super().__init__(app)
        self._max_body_bytes = max_body_bytes

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                parsed_len = int(content_length)
            except ValueError:
                return _build_middleware_error(
                    request=request,
                    status_code=status.HTTP_400_BAD_REQUEST,
                    code="BAD_REQUEST",
                    message="Header Content-Length không hợp lệ.",
                )
            if parsed_len > self._max_body_bytes:
                return _build_middleware_error(
                    request=request,
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    code="PAYLOAD_TOO_LARGE",
                    message="Dữ liệu gửi lên vượt quá giới hạn cho phép.",
                )

        body = await request.body()
        if len(body) > self._max_body_bytes:
            return _build_middleware_error(
                request=request,
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                code="PAYLOAD_TOO_LARGE",
                message="Dữ liệu gửi lên vượt quá giới hạn cho phép.",
            )
        return await call_next(request)


class RequestTimeoutMiddleware(BaseHTTPMiddleware):
    """Enforce a hard processing timeout on non-streaming API requests."""

    def __init__(self, app: ASGIApp, *, timeout_seconds: float) -> None:
        super().__init__(app)
        self._timeout_seconds = timeout_seconds

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path.endswith("/messages"):
            return await call_next(request)
        try:
            return await asyncio.wait_for(call_next(request), timeout=self._timeout_seconds)
        except TimeoutError:
            return _build_middleware_error(
                request=request,
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                code="REQUEST_TIMEOUT",
                message="Yêu cầu xử lý quá thời gian cho phép.",
            )


def register_middlewares(app: FastAPI, settings: Settings) -> None:
    """Register strict CORS, timeout, body limit, and request-id middleware."""
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
    )
    app.add_middleware(RequestTimeoutMiddleware, timeout_seconds=settings.request_timeout_seconds)
    app.add_middleware(BodySizeLimitMiddleware, max_body_bytes=settings.max_request_body_bytes)
    # Added last so RequestIDMiddleware wraps all inner middleware and populates request_id first.
    app.add_middleware(RequestIDMiddleware)
