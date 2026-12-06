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
