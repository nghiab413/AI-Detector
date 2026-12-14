"""Authentication, session rotation, reuse detection, and account lifecycle service."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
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
    """Client metadata passed from HTTP layer into AuthService."""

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
    """Handles user registration, login, JWT/refresh rotation, logout, and account deletion."""

    def __init__(
        self,
        *,
        settings: Settings,
        passwords: PasswordService,
        tokens: TokenService,
        rate_limiter: AuthRateLimiter,
        audit: AuditService,
        storage: StorageService | None = None,
    ) -> None:
        self._settings = settings
        self._passwords = passwords
        self._tokens = tokens
        self._rate_limiter = rate_limiter
        self._audit = audit
        self._storage = storage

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
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Quá nhiều yêu cầu, vui lòng thử lại sau.",
                headers={"Retry-After": str(result.retry_after_seconds)},
            )

    async def _find_user_by_email(self, session: AsyncSession, email: str) -> User | None:
        stmt = select(User).where(func.lower(User.email) == email.lower())
        return (await session.execute(stmt)).scalar_one_or_none()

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
        if await self._find_user_by_email(session, email) is not None:
            self._passwords.verify_dummy(password)
            await self._record_event(
                session, event_type="auth.register.duplicate", outcome="blocked", ctx=ctx
            )
            await session.commit()
            return RegisterResponse(message=_REGISTER_ACCEPTED_MSG)

        user = User(email=email.lower(), password_hash=self._passwords.hash_password(password))
        session.add(user)
        try:
            await session.flush()
        except IntegrityError:
            await session.rollback()
            return RegisterResponse(message=_REGISTER_ACCEPTED_MSG)

        await self._record_event(
            session, event_type="auth.register", outcome="success", ctx=ctx, user_id=user.id
        )
        await session.commit()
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

        user = await self._find_user_by_email(session, email)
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
        await session.commit()
        return issued

    async def _ensure_not_locked(
        self, session: AsyncSession, *, email: str, ctx: RequestContext
    ) -> None:
        lock_ttl = await self._rate_limiter.get_login_lockout_ttl(email=email)
        if lock_ttl > 0:
            await self._record_event(
                session, event_type="auth.login.locked", outcome="blocked", ctx=ctx
            )
            await session.commit()
            raise AppError(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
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
        await session.commit()
        if applied_lock > 0:
            raise AppError(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Tài khoản tạm thời bị khóa do đăng nhập sai nhiều lần.",
                headers={"Retry-After": str(applied_lock)},
            )
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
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
        session.add(token_record)
        await session.flush()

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
            await session.commit()
            raise AppError(
                status_code=status.HTTP_401_UNAUTHORIZED,
                code="AUTH_TOKEN_EXPIRED",
                message="Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.",
                clear_cookies=_CLEAR_AUTH_COOKIES,
            )

        user = await session.get(User, current.user_id)
        if user is None or not user.is_active:
            await self._revoke_family(session, family_id=current.family_id, now=now)
            await session.commit()
            raise AppError(
                status_code=status.HTTP_401_UNAUTHORIZED,
                code="AUTH_TOKEN_INVALID",
                message="Tài khoản không khả dụng.",
                clear_cookies=_CLEAR_AUTH_COOKIES,
            )

        issued = await self._rotate_token(session, current=current, user=user, now=now, ctx=ctx)
        await session.commit()
        return issued

    async def _load_locked_refresh_token(
        self, session: AsyncSession, raw_refresh_token: str | None
    ) -> RefreshToken:
        if not raw_refresh_token:
            raise AppError(
                status_code=status.HTTP_401_UNAUTHORIZED,
                code="AUTH_TOKEN_INVALID",
                message="Phiên đăng nhập không hợp lệ.",
                clear_cookies=_CLEAR_AUTH_COOKIES,
            )
        token_hash = hash_refresh_token(raw_refresh_token)
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
        current = (await session.execute(stmt)).scalar_one_or_none()
        if current is None:
            raise AppError(
                status_code=status.HTTP_401_UNAUTHORIZED,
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
        await self._revoke_family(session, family_id=current.family_id, now=now)
        await self._record_event(
            session,
            event_type="auth.token.reuse",
            outcome="blocked",
            ctx=ctx,
            user_id=current.user_id,
            metadata={"family_id": str(current.family_id)},
        )
        await session.commit()
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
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
        new_row = (
            await session.execute(select(RefreshToken).where(RefreshToken.token_hash == new_hash))
        ).scalar_one()
        current.replaced_by = new_row.id
        current.revoked_at = now
        await self._record_event(
            session, event_type="auth.refresh.success", outcome="success", ctx=ctx, user_id=user.id
        )
        return issued

    async def _revoke_family(
        self, session: AsyncSession, *, family_id: uuid.UUID, now: datetime
    ) -> None:
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await session.execute(stmt)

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
        row = (
            await session.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
        ).scalar_one_or_none()
        if row is None:
            return
        await self._revoke_family(session, family_id=row.family_id, now=datetime.now(UTC))
        await self._record_event(
            session, event_type="auth.logout", outcome="success", ctx=ctx, user_id=row.user_id
        )
        await session.commit()

    async def logout_all(
        self,
        session: AsyncSession,
        *,
        user: User,
        ctx: RequestContext,
    ) -> None:
        """Revoke every active refresh token belonging to the authenticated user."""
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        await session.execute(stmt)
        await self._record_event(
            session, event_type="auth.logout_all", outcome="success", ctx=ctx, user_id=user.id
        )
        await session.commit()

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
            await session.commit()
            raise AppError(
                status_code=status.HTTP_401_UNAUTHORIZED,
                code="AUTH_INVALID_CREDENTIALS",
                message=_INVALID_CREDENTIALS_MSG,
            )

        await self._record_event(
            session, event_type="account.deleted", outcome="success", ctx=ctx, user_id=user.id
        )
        if self._storage is not None:
            await self._storage.delete_prefix(f"users/{user.id}/")
        await session.delete(user)
        await session.commit()

    async def change_password(
        self,
        session: AsyncSession,
        *,
        user: User,
        current_password: str,
        new_password: str,
        ctx: RequestContext,
    ) -> None:
        """Verify the current password, replace its Argon2 hash, and revoke sessions."""
        if not self._passwords.verify_password(current_password, user.password_hash):
            await self._record_event(
                session,
                event_type="account.password_change.failed",
                outcome="failure",
                ctx=ctx,
                user_id=user.id,
            )
            await session.commit()
            raise AppError(
                status_code=status.HTTP_401_UNAUTHORIZED,
                code="AUTH_INVALID_CREDENTIALS",
                message=_INVALID_CREDENTIALS_MSG,
            )

        if current_password == new_password:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="PASSWORD_UNCHANGED",
                message="Mật khẩu mới phải khác mật khẩu hiện tại.",
            )

        user.password_hash = self._passwords.hash_password(new_password)
        revoke_stmt = (
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=datetime.now(UTC))
        )
        await session.execute(revoke_stmt)
        await self._record_event(
            session,
            event_type="account.password_changed",
            outcome="success",
            ctx=ctx,
            user_id=user.id,
        )
        await session.commit()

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
