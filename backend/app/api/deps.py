"""Shared FastAPI HTTP dependencies for authentication, CSRF, and service wiring."""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Annotated

from fastapi import Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.rate_limit import AuthRateLimiter
from app.core.security import PasswordService, TokenService, constant_time_equals
from app.db.session import get_db_session, get_session_factory
from app.models.user import User
from app.services.admin import AdminService
from app.services.analyses import AnalysisService
from app.services.audit import AuditService
from app.services.auth import AuthService, RequestContext
from app.services.chat import ChatService, ConcurrentStreamLimiter
from app.services.deepseek import DeepSeekClient, TokenBudgetTracker
from app.services.files import FileService
from app.services.queue import JobQueueService
from app.services.storage import StorageService

REFRESH_COOKIE_NAME = "refresh_token"
CSRF_COOKIE_NAME = "csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"


def get_app_settings(request: Request) -> Settings:
    """Return validated application settings stored on app.state."""
    settings: Settings = request.app.state.settings
    return settings


def get_request_context(request: Request) -> RequestContext:
    """Extract trusted client IP (Nginx X-Real-IP), user-agent, and request_id."""
    real_ip = request.headers.get("X-Real-IP")
    client_host = request.client.host if request.client else None
    ip_address = real_ip.strip() if real_ip else client_host
    return RequestContext(
        ip_address=ip_address,
        user_agent=request.headers.get("User-Agent"),
        request_id=str(getattr(request.state, "request_id", "")) or None,
    )


def get_auth_service(request: Request) -> AuthService:
    """Assemble AuthService from initialized app-level singletons."""
    settings: Settings = request.app.state.settings
    passwords: PasswordService = request.app.state.password_service
    tokens: TokenService = request.app.state.token_service
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    storage: StorageService = request.app.state.storage_service
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    return AuthService(
        settings=settings,
        passwords=passwords,
        tokens=tokens,
        rate_limiter=rate_limiter,
        audit=audit,
        storage=storage,
    )


def get_file_service(request: Request) -> FileService:
    """Assemble FileService from initialized app-level singletons."""
    settings: Settings = request.app.state.settings
    storage: StorageService = request.app.state.storage_service
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    return FileService(
        settings=settings,
        storage=storage,
        rate_limiter=rate_limiter,
        audit=audit,
        queue=queue,
    )


def get_analysis_service(request: Request) -> AnalysisService:
    """Assemble AnalysisService from initialized app-level singletons."""
    settings: Settings = request.app.state.settings
    storage: StorageService = request.app.state.storage_service
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    queue: JobQueueService | None = getattr(request.app.state, "job_queue_service", None)
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    return AnalysisService(
        settings=settings,
        storage=storage,
        rate_limiter=rate_limiter,
        audit=audit,
        queue=queue,
    )


def get_chat_service(request: Request) -> ChatService:
    """Assemble ChatService from initialized app-level singletons."""
    settings: Settings = request.app.state.settings
    rate_limiter: AuthRateLimiter = request.app.state.auth_rate_limiter
    stream_limiter: ConcurrentStreamLimiter = request.app.state.chat_stream_limiter
    deepseek_client: DeepSeekClient = request.app.state.deepseek_client
    budget_tracker: TokenBudgetTracker | None = getattr(
        request.app.state, "deepseek_budget_tracker", None
    )
    return ChatService(
        settings=settings,
        rate_limiter=rate_limiter,
        stream_limiter=stream_limiter,
        deepseek_client=deepseek_client,
        budget_tracker=budget_tracker,
    )


def get_admin_service(_request: Request) -> AdminService:
    """Create a stateless admin aggregate service."""
    return AdminService()


def get_db_session_factory(
    request: Request,
) -> Callable[[], AbstractAsyncContextManager[AsyncSession]]:
    """Return async session factory for background SSE persistence."""
    override: Callable[[], AbstractAsyncContextManager[AsyncSession]] | None = getattr(
        request.app.state, "db_session_factory", None
    )
    if override is not None:
        return override
    return get_session_factory()


def verify_csrf(request: Request) -> None:
    """Enforce Origin/Sec-Fetch-Site and double-submit CSRF token on cookie endpoints."""
    settings: Settings = request.app.state.settings

    origin = request.headers.get("Origin")
    if origin is not None and origin not in settings.allowed_origins:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="CSRF_FAILED",
            message="Kiểm tra CSRF thất bại.",
        )

    sec_fetch_site = request.headers.get("Sec-Fetch-Site")
    if sec_fetch_site is not None and sec_fetch_site not in ("same-origin", "none"):
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="CSRF_FAILED",
            message="Kiểm tra CSRF thất bại.",
        )

    cookie_csrf = request.cookies.get(CSRF_COOKIE_NAME)
    header_csrf = request.headers.get(CSRF_HEADER_NAME)
    if not cookie_csrf or not header_csrf or not constant_time_equals(cookie_csrf, header_csrf):
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="CSRF_FAILED",
            message="Thiếu hoặc sai mã CSRF.",
        )


async def get_current_user(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> User:
    """Authenticate Bearer JWT and load active user strictly from JWT `sub`."""
    auth_header = request.headers.get("Authorization", "")
    scheme, _, token = auth_header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_TOKEN_INVALID",
            message="Thiếu hoặc sai thông tin xác thực.",
        )

    token_service: TokenService = request.app.state.token_service
    try:
        claims = token_service.verify_access_token(token.strip())
    except ValueError as exc:
        code = "AUTH_TOKEN_EXPIRED" if str(exc) == "TOKEN_EXPIRED" else "AUTH_TOKEN_INVALID"
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code=code,
            message="Token xác thực không hợp lệ hoặc đã hết hạn.",
        ) from exc

    user = await session.get(User, claims.user_id)
    if user is None or not user.is_active:
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="AUTH_TOKEN_INVALID",
            message="Tài khoản không khả dụng.",
        )
    return user


def require_admin(
    current_user: Annotated[User, Depends(get_current_user)],
) -> User:
    """Require the authenticated account to have the admin role."""
    if current_user.role != "admin":
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="Bạn không có quyền truy cập chức năng quản trị.",
        )
    return current_user
