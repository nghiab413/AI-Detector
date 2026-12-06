"""HTTP-agnostic domain exception definitions shared by services and exception handlers."""

from app.schemas.common import ErrorDetail


class AppError(Exception):
    """Base structured domain error mapped to ErrorResponse by the HTTP layer."""

    def __init__(
        self,
        *,
        status_code: int,
        code: str,
        message: str,
        message_key: str | None = None,
        message_params: dict[str, str | int] | None = None,
        details: list[ErrorDetail] | None = None,
        headers: dict[str, str] | None = None,
        clear_cookies: tuple[tuple[str, str], ...] = (),
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.message_key = message_key
        self.message_params = message_params
        self.details = details
        self.headers = headers
        self.clear_cookies = clear_cookies
