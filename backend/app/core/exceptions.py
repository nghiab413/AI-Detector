"""Unified application exceptions and FastAPI error handlers."""

from typing import Any

import structlog
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.domain_errors import AppError
from app.core.i18n import (
    DEFAULT_LOCALE,
    normalize_locale,
    parse_accept_language,
    translate_error_message,
    translate_validation_detail,
)
from app.schemas.common import ErrorBody, ErrorDetail, ErrorResponse

__all__ = ["AppError", "register_exception_handlers"]

logger = structlog.get_logger(__name__)

_STATUS_TO_CODE: dict[int, str] = {
    status.HTTP_400_BAD_REQUEST: "BAD_REQUEST",
    status.HTTP_401_UNAUTHORIZED: "AUTH_TOKEN_INVALID",
    status.HTTP_403_FORBIDDEN: "FORBIDDEN",
    status.HTTP_404_NOT_FOUND: "RESOURCE_NOT_FOUND",
    status.HTTP_405_METHOD_NOT_ALLOWED: "METHOD_NOT_ALLOWED",
    status.HTTP_409_CONFLICT: "CONFLICT",
    status.HTTP_413_CONTENT_TOO_LARGE: "PAYLOAD_TOO_LARGE",
    status.HTTP_422_UNPROCESSABLE_CONTENT: "VALIDATION_ERROR",
    status.HTTP_428_PRECONDITION_REQUIRED: "PRECONDITION_REQUIRED",
    status.HTTP_429_TOO_MANY_REQUESTS: "RATE_LIMITED",
    status.HTTP_503_SERVICE_UNAVAILABLE: "UPSTREAM_UNAVAILABLE",
    status.HTTP_504_GATEWAY_TIMEOUT: "REQUEST_TIMEOUT",
}


def _request_id(request: Request) -> str:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else "unknown"


def _request_locale(request: Request) -> str:
    state_locale = getattr(request.state, "locale", None)
    if isinstance(state_locale, str) and state_locale:
        return normalize_locale(state_locale)
    return parse_accept_language(request.headers.get("Accept-Language"), default=DEFAULT_LOCALE)


def _error_json(
    *,
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: list[ErrorDetail] | None = None,
    headers: dict[str, str] | None = None,
    clear_cookies: tuple[tuple[str, str], ...] = (),
) -> JSONResponse:
    rid = _request_id(request)
    locale = _request_locale(request)
    payload = ErrorResponse(
        error=ErrorBody(
            code=code,
            message=message,
            request_id=rid,
            details=details,
        )
    )
    response_headers = {"X-Request-ID": rid, "Content-Language": locale}
    if headers:
        response_headers.update(headers)
    response = JSONResponse(
        status_code=status_code,
        content=payload.model_dump(exclude_none=True),
        headers=response_headers,
    )
    for cookie_name, cookie_path in clear_cookies:
        response.delete_cookie(
            key=cookie_name,
            path=cookie_path,
            httponly=(cookie_name == "refresh_token"),
            secure=True,
            samesite="strict",
        )
    return response


# Pydantic error list is untyped
def _extract_validation_details(errors: Any, *, locale: str) -> list[ErrorDetail]:
    details: list[ErrorDetail] = []
    for err in errors:
        loc = err.get("loc", ())
        field_parts = [str(part) for part in loc if part not in ("body", "query", "path")]
        field_name = ".".join(field_parts) if field_parts else None
        err_type = str(err.get("type", "default"))
        ctx_raw = err.get("ctx")
        ctx = ctx_raw if isinstance(ctx_raw, dict) else None
        raw_msg = str(err.get("msg", ""))
        msg = translate_validation_detail(
            err_type=err_type,
            ctx=ctx,
            locale=locale,
            fallback=raw_msg or None,
        )
        details.append(ErrorDetail(field=field_name, message=msg))
    return details


def register_exception_handlers(app: FastAPI) -> None:
    """Attach unified safe error handlers with localized messages (`vi`/`en`)."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        locale = _request_locale(request)
        localized = translate_error_message(
            code=exc.code,
            locale=locale,
            message_key=exc.message_key,
            message_params=exc.message_params,
            fallback=exc.message,
        )
        return _error_json(
            request=request,
            status_code=exc.status_code,
            code=exc.code,
            message=localized,
            details=exc.details,
            headers=exc.headers,
            clear_cookies=exc.clear_cookies,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        locale = _request_locale(request)
        return _error_json(
            request=request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            message=translate_error_message(
                code="VALIDATION_ERROR",
                locale=locale,
                fallback="Dữ liệu đầu vào không hợp lệ.",
            ),
            details=_extract_validation_details(exc.errors(), locale=locale),
        )

    @app.exception_handler(ValidationError)
    async def handle_pydantic_validation(request: Request, exc: ValidationError) -> JSONResponse:
        locale = _request_locale(request)
        return _error_json(
            request=request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            message=translate_error_message(
                code="VALIDATION_ERROR",
                locale=locale,
                fallback="Dữ liệu đầu vào không hợp lệ.",
            ),
            details=_extract_validation_details(exc.errors(), locale=locale),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        locale = _request_locale(request)
        code = _STATUS_TO_CODE.get(exc.status_code, "HTTP_ERROR")
        message = translate_error_message(
            code=code,
            locale=locale,
            fallback="Yêu cầu không hợp lệ.",
        )
        return _error_json(
            request=request,
            status_code=exc.status_code,
            code=code,
            message=message,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        locale = _request_locale(request)
        logger.error(
            "unhandled_exception",
            error_type=type(exc).__name__,
            path=request.url.path,
            method=request.method,
        )
        return _error_json(
            request=request,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_ERROR",
            message=translate_error_message(
                code="INTERNAL_ERROR",
                locale=locale,
                fallback="Đã xảy ra lỗi hệ thống nội bộ.",
            ),
        )
