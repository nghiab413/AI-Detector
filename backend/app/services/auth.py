"""Authentication, session rotation, reuse detection, and account lifecycle service."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.rate_limit import AuthRateLimiter
from app.core.security import (
    PasswordService,
    TokenService,
    generate_csrf_token,
    generate_refresh_token,
    hash_refresh_token,
)
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.user_repository import UserRepository
from app.schemas.audit import AuditEventCreate, AuditOutcome
from app.schemas.user import AuthTokenResponse, RegisterResponse, UserPublic
from app.services.audit import AuditService, hash_ip_address
from app.services.storage import StorageService

_INVALID_CREDENTIALS_MSG = "Email hoặc mật khẩu không đúng."
_REGISTER_ACCEPTED_MSG = "Yêu cầu đăng ký đã được tiếp nhận. Vui lòng đăng nhập để tiếp tục."
_CLEAR_AUTH_COOKIES: tuple[tuple[str, str], ...] = (
    ("refresh_token", "/api/v1/auth"),
    ("csrf_token", "/"),
)


@dataclass(frozen=True, slots=True)
class RequestContext:
    """Client metadata passed from controller layer into domain services."""

    ip_address: str | None
    user_agent: str | None
    request_id: str | None


@dataclass(frozen=True, slots=True)
class IssuedSession:
    """Tokens issued on login or refresh (refresh_token goes to cookie only)."""

    response: AuthTokenResponse
    refresh_token: str
    csrf_token: str


def _sanitize_user_agent(raw_ua: str | None) -> str | None:
    if not raw_ua:
        return None
    cleaned = "".join(ch for ch in raw_ua if ch.isprintable()).strip()
    return cleaned[:160] if cleaned else None


class AuthService:
    """HTTP-agnostic auth domain service delegating persistence strictly to repositories."""

    def __init__(
        self,
        *,
        settings: Settings,
        passwords: PasswordService,
        tokens: TokenService,
        rate_limiter: AuthRateLimiter,
        audit: AuditService,
        storage: StorageService | None = None,
        user_repo: UserRepository | None = None,
        refresh_token_repo: RefreshTokenRepository | None = None,
    ) -> None:
        self._settings = settings
        self._passwords = passwords
        self._tokens = tokens
        self._rate_limiter = rate_limiter
        self._audit = audit
        self._storage = storage
        self._users = user_repo or UserRepository()
        self._refresh_tokens = refresh_token_repo or RefreshTokenRepository()

    async def get_active_user(self, session: AsyncSession, *, user_id: uuid.UUID) -> User:
        """Load active user by ID or raise 401 domain error."""
        user = await self._users.get_by_id(session, user_id)
        if user is None or not user.is_active:
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="AUTH_TOKEN_INVALID",
                message="Tài khoản không khả dụng.",
            )
        return user

    async def _enforce_ip_limit(
        self, *, namespace: str, ip_address: str | None, limit: int, window_seconds: int
    ) -> None:
        result = await self._rate_limiter.check_rate_limit(
            namespace=namespace,
            identifier=ip_address or "unknown",
            limit=limit,
            window_seconds=window_seconds,
        )
        if not result.allowed:
            raise AppError(
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Quá nhiều yêu cầu, vui lòng thử lại sau.",
                headers={"Retry-After": str(result.retry_after_seconds)},
            )

    async def register(
        self,
        session: AsyncSession,
        *,
        email: str,
        password: str,
        ctx: RequestContext,
    ) -> RegisterResponse:
        """Register a new account with anti-enumeration uniform response and timing."""
        await self._enforce_ip_limit(
            namespace="register_ip",
            ip_address=ctx.ip_address,
            limit=self._settings.auth_register_ip_limit,
            window_seconds=self._settings.auth_login_window_seconds,
        )
        if await self._users.get_by_email(session, email) is not None:
            self._passwords.verify_dummy(password)
            await self._record_event(
                session, event_type="auth.register.duplicate", outcome="blocked", ctx=ctx
            )
            return RegisterResponse(message=_REGISTER_ACCEPTED_MSG)

        user = User(email=email.lower(), password_hash=self._passwords.hash_password(password))
        try:
            async with session.begin_nested():
                await self._users.add(session, user)
        except IntegrityError:
            return RegisterResponse(message=_REGISTER_ACCEPTED_MSG)

        await self._record_event(
            session, event_type="auth.register", outcome="success", ctx=ctx, user_id=user.id
        )
        return RegisterResponse(message=_REGISTER_ACCEPTED_MSG)

    async def login(
        self,
        session: AsyncSession,
        *,
        email: str,
        password: str,
        ctx: RequestContext,
    ) -> IssuedSession:
        """Authenticate user with constant-time dummy verify and progressive lockout."""
        await self._enforce_ip_limit(
            namespace="login_ip",
            ip_address=ctx.ip_address,
            limit=self._settings.auth_login_ip_limit,
            window_seconds=self._settings.auth_login_window_seconds,
        )
        await self._ensure_not_locked(session, email=email, ctx=ctx)

        user = await self._users.get_by_email(session, email)
        if user is None:
            self._passwords.verify_dummy(password)
            valid = False
        else:
            valid = self._passwords.verify_password(password, user.password_hash)

        if not valid or user is None or not user.is_active:
            await self._handle_failed_login(session, email=email, user=user, ctx=ctx)

        assert user is not None
        await self._rate_limiter.reset_login_failures(email=email)
        issued = await self._issue_new_session(session, user=user, family_id=uuid.uuid4(), ctx=ctx)
        await self._record_event(
            session, event_type="auth.login.success", outcome="success", ctx=ctx, user_id=user.id
        )
        return issued

    async def _ensure_not_locked(
        self, session: AsyncSession, *, email: str, ctx: RequestContext
    ) -> None:
        lock_ttl = await self._rate_limiter.get_login_lockout_ttl(email=email)
        if lock_ttl > 0:
            await self._record_event(
                session, event_type="auth.login.locked", outcome="blocked", ctx=ctx
            )
            raise AppError(
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Tài khoản tạm thời bị khóa do đăng nhập sai nhiều lần.",
                headers={"Retry-After": str(lock_ttl)},
            )

    async def _handle_failed_login(
        self,
        session: AsyncSession,
        *,
        email: str,
        user: User | None,
        ctx: RequestContext,
    ) -> None:
        applied_lock = await self._rate_limiter.record_login_failure(email=email)
        await self._record_event(
            session,
            event_type="auth.login.failed",
            outcome="failure",
            ctx=ctx,
            user_id=user.id if user is not None else None,
            metadata={"locked_seconds": applied_lock},
        )
        if applied_lock > 0:
            raise AppError(
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Tài khoản tạm thời bị khóa do đăng nhập sai nhiều lần.",
                headers={"Retry-After": str(applied_lock)},
            )
        raise AppError(
            status_code=HTTPStatus.UNAUTHORIZED,
            code="AUTH_INVALID_CREDENTIALS",
            message=_INVALID_CREDENTIALS_MSG,
        )

    async def _issue_new_session(
        self,
        session: AsyncSession,
        *,
        user: User,
        family_id: uuid.UUID,
        ctx: RequestContext,
    ) -> IssuedSession:
        now = datetime.now(UTC)
        raw_refresh = generate_refresh_token()
        csrf_token = generate_csrf_token()
        token_record = RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw_refresh),
            family_id=family_id,
            expires_at=now + timedelta(days=self._settings.jwt_refresh_ttl_days),
            ip_hash=hash_ip_address(ctx.ip_address, salt=self._settings.require_jwt_secret()),
            user_agent_short=_sanitize_user_agent(ctx.user_agent),
        )
        await self._refresh_tokens.add(session, token_record)

        access_token = self._tokens.create_access_token(user_id=user.id, now=now)
        response = AuthTokenResponse(
            access_token=access_token,
            expires_in=self._tokens.access_ttl_seconds,
            user=UserPublic.model_validate(user),
            csrf_token=csrf_token,
        )
        return IssuedSession(response=response, refresh_token=raw_refresh, csrf_token=csrf_token)

    async def refresh(
        self,
        session: AsyncSession,
        *,
        raw_refresh_token: str | None,
        ctx: RequestContext,
    ) -> IssuedSession:
        """Rotate refresh token under row lock and revoke entire family on reuse."""
        await self._enforce_ip_limit(
            namespace="refresh_ip",
            ip_address=ctx.ip_address,
            limit=self._settings.auth_refresh_ip_limit,
            window_seconds=self._settings.auth_login_window_seconds,
        )
        current = await self._load_locked_refresh_token(session, raw_refresh_token)
        now = datetime.now(UTC)
        if current.revoked_at is not None or current.replaced_by is not None:
            await self._handle_reused_refresh(session, current=current, now=now, ctx=ctx)

        if current.expires_at <= now:
            current.revoked_at = now
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="AUTH_TOKEN_EXPIRED",
                message="Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.",
                clear_cookies=_CLEAR_AUTH_COOKIES,
            )

        user = await self._users.get_by_id(session, current.user_id)
        if user is None or not user.is_active:
            await self._refresh_tokens.revoke_family(
                session, family_id=current.family_id, revoked_at=now
            )
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="AUTH_TOKEN_INVALID",
                message="Tài khoản không khả dụng.",
                clear_cookies=_CLEAR_AUTH_COOKIES,
            )

        return await self._rotate_token(session, current=current, user=user, now=now, ctx=ctx)

    async def _load_locked_refresh_token(
        self, session: AsyncSession, raw_refresh_token: str | None
    ) -> RefreshToken:
        if not raw_refresh_token:
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="AUTH_TOKEN_INVALID",
                message="Phiên đăng nhập không hợp lệ.",
                clear_cookies=_CLEAR_AUTH_COOKIES,
            )
        token_hash = hash_refresh_token(raw_refresh_token)
        current = await self._refresh_tokens.get_by_hash_for_update(session, token_hash)
        if current is None:
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="AUTH_TOKEN_INVALID",
                message="Phiên đăng nhập không hợp lệ.",
                clear_cookies=_CLEAR_AUTH_COOKIES,
            )
        return current

    async def _handle_reused_refresh(
        self,
        session: AsyncSession,
        *,
        current: RefreshToken,
        now: datetime,
        ctx: RequestContext,
    ) -> None:
        await self._refresh_tokens.revoke_family(
            session, family_id=current.family_id, revoked_at=now
        )
        await self._record_event(
            session,
            event_type="auth.token.reuse",
            outcome="blocked",
            ctx=ctx,
            user_id=current.user_id,
            metadata={"family_id": str(current.family_id)},
        )
        raise AppError(
            status_code=HTTPStatus.UNAUTHORIZED,
            code="AUTH_REFRESH_REUSED",
            message="Phát hiện tái sử dụng phiên đăng nhập; toàn bộ phiên đã bị thu hồi.",
            clear_cookies=_CLEAR_AUTH_COOKIES,
        )

    async def _rotate_token(
        self,
        session: AsyncSession,
        *,
        current: RefreshToken,
        user: User,
        now: datetime,
        ctx: RequestContext,
    ) -> IssuedSession:
        issued = await self._issue_new_session(
            session, user=user, family_id=current.family_id, ctx=ctx
        )
        new_hash = hash_refresh_token(issued.refresh_token)
        new_row = await self._refresh_tokens.get_by_hash(session, new_hash)
        assert new_row is not None
        current.replaced_by = new_row.id
        current.revoked_at = now
        await self._record_event(
            session, event_type="auth.refresh.success", outcome="success", ctx=ctx, user_id=user.id
        )
        return issued

    async def logout(
        self,
        session: AsyncSession,
        *,
        raw_refresh_token: str | None,
        ctx: RequestContext,
    ) -> None:
        """Revoke the current refresh token family."""
        if not raw_refresh_token:
            return
        token_hash = hash_refresh_token(raw_refresh_token)
        row = await self._refresh_tokens.get_by_hash(session, token_hash)
        if row is None:
            return
        await self._refresh_tokens.revoke_family(
            session, family_id=row.family_id, revoked_at=datetime.now(UTC)
        )
        await self._record_event(
            session, event_type="auth.logout", outcome="success", ctx=ctx, user_id=row.user_id
        )

    async def logout_all(
        self,
        session: AsyncSession,
        *,
        user: User,
        ctx: RequestContext,
    ) -> None:
        """Revoke every active refresh token belonging to the authenticated user."""
        await self._refresh_tokens.revoke_all_for_user(
            session, user_id=user.id, revoked_at=datetime.now(UTC)
        )
        await self._record_event(
            session, event_type="auth.logout_all", outcome="success", ctx=ctx, user_id=user.id
        )

    async def delete_account(
        self,
        session: AsyncSession,
        *,
        user: User,
        password: str,
        ctx: RequestContext,
    ) -> None:
        """Re-authenticate password and permanently delete user and cascaded data."""
        if not self._passwords.verify_password(password, user.password_hash):
            await self._record_event(
                session,
                event_type="account.delete.failed",
                outcome="failure",
                ctx=ctx,
                user_id=user.id,
            )
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="AUTH_INVALID_CREDENTIALS",
                message=_INVALID_CREDENTIALS_MSG,
            )

        await self._record_event(
            session, event_type="account.deleted", outcome="success", ctx=ctx, user_id=user.id
        )
        if self._storage is not None:
            await self._storage.delete_prefix(f"users/{user.id}/")
        await self._users.delete(session, user)

    async def _record_event(
        self,
        session: AsyncSession,
        *,
        event_type: str,
        outcome: AuditOutcome,
        ctx: RequestContext,
        user_id: uuid.UUID | None = None,
        metadata: dict[str, object] | None = None,
    ) -> None:
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user_id,
                event_type=event_type,
                resource_type="user",
                resource_id=user_id,
                outcome=outcome,
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata=metadata or {},
            ),
        )
