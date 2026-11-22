"""Unified application exceptions and FastAPI error handlers."""

from typing import Any

import structlog
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.schemas.common import ErrorBody, ErrorDetail, ErrorResponse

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
    status.HTTP_429_TOO_MANY_REQUESTS: "RATE_LIMITED",
    status.HTTP_503_SERVICE_UNAVAILABLE: "UPSTREAM_UNAVAILABLE",
    status.HTTP_504_GATEWAY_TIMEOUT: "REQUEST_TIMEOUT",
}


class AppError(Exception):
    """Base structured domain/HTTP error mapped to ErrorResponse."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        details: list[ErrorDetail] | None = None,
        headers: dict[str, str] | None = None,
        clear_cookies: tuple[tuple[str, str], ...] = (),
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details
        self.headers = headers
        self.clear_cookies = clear_cookies


def _request_id(request: Request) -> str:
    rid = getattr(request.state, "request_id", None)
    return str(rid) if rid else "unknown"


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
    payload = ErrorResponse(
        error=ErrorBody(
            code=code,
            message=message,
            request_id=rid,
            details=details,
        )
    )
    response_headers = {"X-Request-ID": rid}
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


def _extract_validation_details(errors: Any) -> list[ErrorDetail]:  # Pydantic error list is untyped
    details: list[ErrorDetail] = []
    for err in errors:
        loc = err.get("loc", ())
        field_parts = [str(part) for part in loc if part not in ("body", "query", "path")]
        field_name = ".".join(field_parts) if field_parts else None
        msg = str(err.get("msg", "Giá trị không hợp lệ."))
        details.append(ErrorDetail(field=field_name, message=msg))
    return details


def register_exception_handlers(app: FastAPI) -> None:
    """Attach unified safe error handlers that never leak internals."""

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return _error_json(
            request=request,
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
            headers=exc.headers,
            clear_cookies=exc.clear_cookies,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return _error_json(
            request=request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            message="Dữ liệu đầu vào không hợp lệ.",
            details=_extract_validation_details(exc.errors()),
        )

    @app.exception_handler(ValidationError)
    async def handle_pydantic_validation(request: Request, exc: ValidationError) -> JSONResponse:
        return _error_json(
            request=request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            message="Dữ liệu đầu vào không hợp lệ.",
            details=_extract_validation_details(exc.errors()),
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _STATUS_TO_CODE.get(exc.status_code, "HTTP_ERROR")
        message = (
            "Không tìm thấy tài nguyên."
            if exc.status_code == status.HTTP_404_NOT_FOUND
            else "Yêu cầu không hợp lệ."
        )
        return _error_json(
            request=request,
            status_code=exc.status_code,
            code=code,
            message=message,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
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
            message="Đã xảy ra lỗi hệ thống nội bộ.",
        )
