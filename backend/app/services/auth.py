"""Authentication, session rotation, reuse detection, email verification, & password reset."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import normalize_locale
from app.core.rate_limit import AuthRateLimiter
from app.core.security import (
    PasswordService,
    TokenService,
    generate_csrf_token,
    generate_opaque_token,
    generate_refresh_token,
    hash_opaque_token,
    hash_refresh_token,
)
from app.models.auth_v2 import EmailVerificationToken, LoginEvent, PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.repositories.auth_token_repository import AuthTokenRepository
from app.repositories.login_event_repository import LoginEventRepository
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.repositories.system_settings_repository import SystemSettingsRepository
from app.repositories.user_repository import UserRepository
from app.schemas.audit import AuditEventCreate, AuditOutcome
from app.schemas.user import (
    AcceptedMessageResponse,
    AuthTokenResponse,
    RegisterResponse,
    UserPublic,
)
from app.services.audit import AuditService, hash_ip_address
from app.services.auth_emails import (
    OutgoingEmail,
    approx_region,
    build_new_device_login_email,
    build_password_changed_email,
    build_password_reset_email,
    build_verification_email,
    dispatch_outgoing_emails,
    sanitize_user_agent,
    summarize_device,
)
from app.services.mailer import mask_email
from app.services.queue import JobQueueService
from app.services.storage import StorageService

_INVALID_CREDENTIALS_MSG = "Email hoặc mật khẩu không đúng."
_REGISTER_ACCEPTED_MSG = "Yêu cầu đăng ký đã được tiếp nhận. Vui lòng đăng nhập để tiếp tục."
_RESET_ACCEPTED_MSG = "Nếu email tồn tại trong hệ thống, hướng dẫn đặt lại mật khẩu đã được gửi."
_VERIFY_ACCEPTED_MSG = "Email xác minh đã được đưa vào hàng đợi gửi nếu tài khoản chưa xác minh."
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
    locale: str = "vi"


@dataclass(frozen=True, slots=True)
class RegisterOutcome:
    """Registration API response alongside post-commit verification email payloads."""

    response: RegisterResponse
    pending_emails: tuple[OutgoingEmail, ...] = ()


@dataclass(frozen=True, slots=True)
class IssuedSession:
    """Tokens issued on login or refresh (refresh_token goes to cookie only)."""

    response: AuthTokenResponse
    refresh_token: str
    csrf_token: str
    pending_emails: tuple[OutgoingEmail, ...] = ()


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
        queue: JobQueueService | None = None,
        user_repo: UserRepository | None = None,
        refresh_token_repo: RefreshTokenRepository | None = None,
        auth_token_repo: AuthTokenRepository | None = None,
        login_event_repo: LoginEventRepository | None = None,
        system_settings_repo: SystemSettingsRepository | None = None,
    ) -> None:
        self._settings = settings
        self._passwords = passwords
        self._tokens = tokens
        self._rate_limiter = rate_limiter
        self._audit = audit
        self._storage = storage
        self._queue = queue
        self._users = user_repo or UserRepository()
        self._refresh_tokens = refresh_token_repo or RefreshTokenRepository()
        self._auth_tokens = auth_token_repo or AuthTokenRepository()
        self._login_events = login_event_repo or LoginEventRepository()
        self._system_settings = system_settings_repo or SystemSettingsRepository()

    def build_user_public(self, user: User) -> UserPublic:
        """Convert User ORM into public DTO with short-lived avatar URL if present."""
        dto = UserPublic.model_validate(user).model_copy(
            update={"has_password": user.password_hash is not None}
        )
        if user.avatar_object_key and self._storage is not None:
            presigned = self._storage.create_presigned_get(
                object_key=user.avatar_object_key,
                download_filename="avatar.webp",
                content_type="image/webp",
                expires_in=self._settings.presign_get_ttl_seconds,
            )
            return dto.model_copy(update={"avatar_url": presigned.url})
        return dto

    async def dispatch_emails(self, emails: tuple[OutgoingEmail, ...]) -> None:
        """Enqueue pending transactional emails after DB commit."""
        await dispatch_outgoing_emails(self._queue, emails)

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

    async def _enforce_rate_limit(
        self, *, namespace: str, identifier: str, limit: int, window_seconds: int
    ) -> None:
        result = await self._rate_limiter.check_rate_limit(
            namespace=namespace,
            identifier=identifier or "unknown",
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

    async def _record_login_event(
        self,
        session: AsyncSession,
        *,
        email: str,
        outcome: str,
        ctx: RequestContext,
        user_id: uuid.UUID | None = None,
        method: str = "password",
        is_new_device: bool = False,
    ) -> None:
        ip_hash = hash_ip_address(ctx.ip_address, salt=self._settings.require_jwt_secret())
        row = LoginEvent(
            user_id=user_id,
            email_masked=mask_email(email),
            method=method,
            outcome=outcome,
            ip_hash=ip_hash,
            region_approx=approx_region(ctx.ip_address),
            device_summary=summarize_device(ctx.user_agent),
            user_agent_short=sanitize_user_agent(ctx.user_agent),
            is_new_device=is_new_device,
        )
        await self._login_events.add(session, row)

    async def register(
        self,
        session: AsyncSession,
        *,
        email: str,
        password: str,
        ctx: RequestContext,
        display_name: str | None = None,
        locale: str | None = None,
    ) -> RegisterOutcome:
        """Register an account with dynamic flag check, anti-enumeration, and verify email."""
        await self._enforce_rate_limit(
            namespace="register_ip",
            identifier=ctx.ip_address or "unknown",
            limit=self._settings.auth_register_ip_limit,
            window_seconds=self._settings.auth_login_window_seconds,
        )
        if not await self._system_settings.is_registration_enabled(session):
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="REGISTRATION_DISABLED",
                message="Tính năng đăng ký tài khoản hiện đang tạm đóng.",
            )

        if await self._users.get_by_email(session, email) is not None:
            self._passwords.verify_dummy(password)
            await self._record_event(
                session, event_type="auth.register.duplicate", outcome="blocked", ctx=ctx
            )
            return RegisterOutcome(response=RegisterResponse(message=_REGISTER_ACCEPTED_MSG))

        resolved_locale = normalize_locale(locale or ctx.locale)
        user = User(
            email=email.lower(),
            password_hash=self._passwords.hash_password(password),
            display_name=display_name,
            locale=resolved_locale,
        )
        try:
            async with session.begin_nested():
                await self._users.add(session, user)
        except IntegrityError:
            return RegisterOutcome(response=RegisterResponse(message=_REGISTER_ACCEPTED_MSG))

        raw_token = generate_opaque_token()
        now = datetime.now(UTC)
        verif = EmailVerificationToken(
            user_id=user.id,
            token_hash=hash_opaque_token(raw_token),
            expires_at=now + timedelta(hours=self._settings.email_verification_ttl_hours),
        )
        await self._auth_tokens.create_email_verification_token(session, verif)
        await self._record_event(
            session, event_type="auth.register", outcome="success", ctx=ctx, user_id=user.id
        )
        mail = build_verification_email(
            to_email=user.email,
            raw_token=raw_token,
            public_origin=self._settings.public_origin,
            locale=resolved_locale,
            ttl_hours=self._settings.email_verification_ttl_hours,
        )
        return RegisterOutcome(
            response=RegisterResponse(message=_REGISTER_ACCEPTED_MSG),
            pending_emails=(mail,),
        )

    async def request_email_verification(
        self,
        session: AsyncSession,
        *,
        user: User,
        ctx: RequestContext,
    ) -> tuple[AcceptedMessageResponse, tuple[OutgoingEmail, ...]]:
        """Rate-limited verification email resend for authenticated users."""
        await self._enforce_rate_limit(
            namespace="verify_resend",
            identifier=str(user.id),
            limit=self._settings.auth_verify_resend_limit,
            window_seconds=self._settings.auth_login_window_seconds,
        )
        if user.email_verified_at is not None:
            return AcceptedMessageResponse(status="accepted", message=_VERIFY_ACCEPTED_MSG), ()

        now = datetime.now(UTC)
        await self._auth_tokens.invalidate_unused_email_verification_tokens(
            session, user_id=user.id, now=now
        )
        raw_token = generate_opaque_token()
        verif = EmailVerificationToken(
            user_id=user.id,
            token_hash=hash_opaque_token(raw_token),
            expires_at=now + timedelta(hours=self._settings.email_verification_ttl_hours),
        )
        await self._auth_tokens.create_email_verification_token(session, verif)
        await self._record_event(
            session,
            event_type="auth.email.verify_requested",
            outcome="success",
            ctx=ctx,
            user_id=user.id,
        )
        mail = build_verification_email(
            to_email=user.email,
            raw_token=raw_token,
            public_origin=self._settings.public_origin,
            locale=user.locale,
            ttl_hours=self._settings.email_verification_ttl_hours,
        )
        return AcceptedMessageResponse(status="accepted", message=_VERIFY_ACCEPTED_MSG), (mail,)

    async def confirm_email_verification(
        self,
        session: AsyncSession,
        *,
        raw_token: str,
        ctx: RequestContext,
    ) -> AcceptedMessageResponse:
        """Atomically consume a single-use verification token and mark email_verified_at."""
        now = datetime.now(UTC)
        consumed = await self._auth_tokens.consume_email_verification_token_atomic(
            session, token_hash=hash_opaque_token(raw_token), now=now
        )
        if consumed is None:
            await self._record_event(
                session, event_type="auth.email.verify_failed", outcome="failure", ctx=ctx
            )
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="INVALID_OR_EXPIRED_TOKEN",
                message="Liên kết hoặc mã xác thực không hợp lệ hoặc đã hết hạn.",
            )

        user = await self._users.get_by_id(session, consumed.user_id)
        if user is None or not user.is_active:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="INVALID_OR_EXPIRED_TOKEN",
                message="Liên kết hoặc mã xác thực không hợp lệ hoặc đã hết hạn.",
            )

        if user.email_verified_at is None:
            user.email_verified_at = now
        await self._record_event(
            session,
            event_type="auth.email.verified",
            outcome="success",
            ctx=ctx,
            user_id=user.id,
        )
        return AcceptedMessageResponse(status="ok", message="Email đã được xác minh.")

    async def request_password_reset(
        self,
        session: AsyncSession,
        *,
        email: str,
        ctx: RequestContext,
    ) -> tuple[AcceptedMessageResponse, tuple[OutgoingEmail, ...]]:
        """Rate-limited, constant-time password reset request always returning 202."""
        await self._enforce_rate_limit(
            namespace="reset_ip",
            identifier=ctx.ip_address or "unknown",
            limit=self._settings.auth_reset_ip_limit,
            window_seconds=self._settings.auth_login_window_seconds,
        )
        await self._enforce_rate_limit(
            namespace="reset_email",
            identifier=email.lower(),
            limit=self._settings.auth_reset_email_limit,
            window_seconds=self._settings.auth_login_window_seconds,
        )

        user = await self._users.get_by_email(session, email)
        self._passwords.verify_dummy(email)

        if user is None or not user.is_active:
            await self._record_event(
                session, event_type="auth.password_reset.unknown", outcome="blocked", ctx=ctx
            )
            return AcceptedMessageResponse(status="accepted", message=_RESET_ACCEPTED_MSG), ()

        now = datetime.now(UTC)
        await self._auth_tokens.invalidate_unused_password_reset_tokens(
            session, user_id=user.id, now=now
        )
        raw_token = generate_opaque_token()
        row = PasswordResetToken(
            user_id=user.id,
            token_hash=hash_opaque_token(raw_token),
            expires_at=now + timedelta(minutes=self._settings.password_reset_ttl_minutes),
        )
        await self._auth_tokens.create_password_reset_token(session, row)
        await self._record_event(
            session,
            event_type="auth.password_reset.requested",
            outcome="success",
            ctx=ctx,
            user_id=user.id,
        )
        mail = build_password_reset_email(
            to_email=user.email,
            raw_token=raw_token,
            public_origin=self._settings.public_origin,
            locale=user.locale,
            ttl_minutes=self._settings.password_reset_ttl_minutes,
        )
        return AcceptedMessageResponse(status="accepted", message=_RESET_ACCEPTED_MSG), (mail,)

    async def confirm_password_reset(
        self,
        session: AsyncSession,
        *,
        raw_token: str,
        new_password: str,
        ctx: RequestContext,
    ) -> tuple[AcceptedMessageResponse, tuple[OutgoingEmail, ...]]:
        """Atomically consume reset token, update Argon2id hash, and revoke ALL sessions."""
        now = datetime.now(UTC)
        consumed = await self._auth_tokens.consume_password_reset_token_atomic(
            session, token_hash=hash_opaque_token(raw_token), now=now
        )
        if consumed is None:
            await self._record_event(
                session, event_type="auth.password_reset.failed", outcome="failure", ctx=ctx
            )
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="INVALID_OR_EXPIRED_TOKEN",
                message="Liên kết hoặc mã xác thực không hợp lệ hoặc đã hết hạn.",
            )

        user = await self._users.get_by_id(session, consumed.user_id)
        if user is None or not user.is_active:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="INVALID_OR_EXPIRED_TOKEN",
                message="Liên kết hoặc mã xác thực không hợp lệ hoặc đã hết hạn.",
            )

        user.password_hash = self._passwords.hash_password(new_password)
        await self._refresh_tokens.revoke_all_for_user(session, user_id=user.id, revoked_at=now)
        await self._rate_limiter.reset_login_failures(email=user.email)
        await self._record_event(
            session,
            event_type="auth.password_reset.completed",
            outcome="success",
            ctx=ctx,
            user_id=user.id,
        )
        mail = build_password_changed_email(
            to_email=user.email,
            public_origin=self._settings.public_origin,
            locale=user.locale,
        )
        return AcceptedMessageResponse(status="ok", message="Mật khẩu đã được đặt lại."), (mail,)

    async def login(
        self,
        session: AsyncSession,
        *,
        email: str,
        password: str,
        ctx: RequestContext,
    ) -> IssuedSession:
        """Authenticate user with dummy timing, lockout, login event log, and device alerts."""
        await self._enforce_rate_limit(
            namespace="login_ip",
            identifier=ctx.ip_address or "unknown",
            limit=self._settings.auth_login_ip_limit,
            window_seconds=self._settings.auth_login_window_seconds,
        )
        await self._ensure_not_locked(session, email=email, ctx=ctx)

        user = await self._users.get_by_email(session, email)
        if user is None or user.password_hash is None:
            self._passwords.verify_dummy(password)
            valid = False
        else:
            valid = self._passwords.verify_password(password, user.password_hash)

        if not valid or user is None or not user.is_active:
            await self._handle_failed_login(session, email=email, user=user, ctx=ctx)

        assert user is not None
        await self._rate_limiter.reset_login_failures(email=email)
        return await self.complete_login_session(session, user=user, method="password", ctx=ctx)

    async def complete_login_session(
        self,
        session: AsyncSession,
        *,
        user: User,
        method: str,
        ctx: RequestContext,
    ) -> IssuedSession:
        """Record login event, detect new device, issue JWT/refresh pair, and prepare alerts."""
        ip_hash = hash_ip_address(ctx.ip_address, salt=self._settings.require_jwt_secret())
        device = summarize_device(ctx.user_agent)
        has_prior = await self._login_events.has_prior_success(session, user_id=user.id)
        known = (
            await self._login_events.has_known_device(
                session, user_id=user.id, device_summary=device, ip_hash=ip_hash
            )
            if has_prior
            else True
        )
        is_new_device = has_prior and not known

        await self._record_login_event(
            session,
            email=user.email,
            outcome="success",
            method=method,
            ctx=ctx,
            user_id=user.id,
            is_new_device=is_new_device,
        )
        issued = await self._issue_new_session(session, user=user, family_id=uuid.uuid4(), ctx=ctx)
        await self._record_event(
            session,
            event_type="auth.login.success",
            outcome="success",
            ctx=ctx,
            user_id=user.id,
            metadata={"method": method},
        )
        if is_new_device:
            alert = build_new_device_login_email(
                to_email=user.email,
                device_summary=device,
                region_approx=approx_region(ctx.ip_address),
                public_origin=self._settings.public_origin,
                locale=user.locale,
            )
            return IssuedSession(
                response=issued.response,
                refresh_token=issued.refresh_token,
                csrf_token=issued.csrf_token,
                pending_emails=(alert,),
            )
        return issued

    async def _ensure_not_locked(
        self, session: AsyncSession, *, email: str, ctx: RequestContext
    ) -> None:
        lock_ttl = await self._rate_limiter.get_login_lockout_ttl(email=email)
        if lock_ttl > 0:
            user = await self._users.get_by_email(session, email)
            await self._record_login_event(
                session,
                email=email,
                outcome="locked",
                ctx=ctx,
                user_id=user.id if user is not None else None,
            )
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
        await self._record_login_event(
            session,
            email=email,
            outcome="locked" if applied_lock > 0 else "failed",
            ctx=ctx,
            user_id=user.id if user is not None else None,
        )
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
            user_agent_short=sanitize_user_agent(ctx.user_agent),
        )
        await self._refresh_tokens.add(session, token_record)

        access_token = self._tokens.create_access_token(user_id=user.id, now=now)
        response = AuthTokenResponse(
            access_token=access_token,
            expires_in=self._tokens.access_ttl_seconds,
            user=self.build_user_public(user),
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
        await self._enforce_rate_limit(
            namespace="refresh_ip",
            identifier=ctx.ip_address or "unknown",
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
        password: str | None = None,
        confirm_email: str | None = None,
        ctx: RequestContext,
    ) -> None:
        """Verify password or passwordless OAuth email confirmation, then delete user."""
        if user.password_hash is not None:
            verified = password is not None and self._passwords.verify_password(
                password, user.password_hash
            )
        else:
            verified = (
                confirm_email is not None and confirm_email.strip().lower() == user.email.lower()
            )
        if not verified:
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
