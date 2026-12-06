"""HTTP-agnostic OAuth 2.0 PKCE + state/nonce transaction & anti-takeover service."""

import base64
import hashlib
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Literal
from urllib.parse import quote, urlsplit

import structlog
from cryptography.fernet import Fernet, InvalidToken
from pydantic import BaseModel, ConfigDict
from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import normalize_locale
from app.core.rate_limit import AuthRateLimiter
from app.core.security import constant_time_equals
from app.models.oauth_identity import OAuthIdentity
from app.models.user import User
from app.repositories.oauth_identity_repository import OAuthIdentityRepository
from app.repositories.system_settings_repository import SystemSettingsRepository
from app.repositories.user_repository import UserRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.oauth import OAuthProviderName
from app.services.audit import AuditService
from app.services.auth import AuthService, IssuedSession, RequestContext
from app.services.auth_emails import OutgoingEmail
from app.services.oauth_client import (
    OAuthProviderClient,
    OAuthUpstreamError,
    OAuthVerifiedProfile,
    generate_pkce_pair,
)

logger = structlog.get_logger(__name__)

OAUTH_TX_COOKIE_NAME = "oauth_tx"
OAUTH_TX_COOKIE_PATH = "/api/v1/auth/oauth"
_OAUTH_TX_REDIS_PREFIX = "oauth:tx:"
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")


class _OAuthCookieBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: str
    provider: OAuthProviderName
    intent: Literal["login", "link"]
    link_user_id: uuid.UUID | None = None


class _OAuthRedisTx(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: str
    provider: OAuthProviderName
    intent: Literal["login", "link"]
    link_user_id: uuid.UUID | None = None
    nonce: str
    code_verifier: str
    redirect_uri: str
    next_path: str
    locale: str
    expires_at_ts: int


@dataclass(frozen=True, slots=True)
class OAuthStartResult:
    """Computed external authorize URL plus short-lived Fernet cookie binding."""

    authorize_url: str
    sealed_cookie: str
    cookie_max_age: int


@dataclass(frozen=True, slots=True)
class OAuthCallbackResult:
    """Computed SPA redirect destination plus optional newly minted login session."""

    redirect_url: str
    issued: IssuedSession | None = None


def _derive_tx_fernet(settings: Settings) -> Fernet:
    material = f"aidetector:oauth_tx:v1:{settings.require_jwt_secret()}".encode()
    key = base64.urlsafe_b64encode(hashlib.sha256(material).digest())
    return Fernet(key)


def _tx_redis_key(settings: Settings, state: str) -> str:
    digest = hashlib.sha256(
        f"oauth_tx:{settings.require_jwt_secret()}:{state}".encode()
    ).hexdigest()
    return f"{_OAUTH_TX_REDIS_PREFIX}{digest}"


def sanitize_next_path(raw: str | None, *, default: str = "/dashboard") -> str:
    """Validate relative post-auth path against open-redirect and control-char vectors."""
    if raw is None:
        return default
    candidate = raw.strip()
    if not candidate:
        return default
    if len(candidate) > 256 or "\\" in candidate or any(ord(ch) < 32 for ch in candidate):
        raise AppError(
            status_code=HTTPStatus.BAD_REQUEST,
            code="VALIDATION_ERROR",
            message="Đường dẫn chuyển hướng không hợp lệ.",
        )
    if not candidate.startswith("/") or candidate.startswith("//"):
        raise AppError(
            status_code=HTTPStatus.BAD_REQUEST,
            code="VALIDATION_ERROR",
            message="Đường dẫn chuyển hướng không hợp lệ.",
        )
    parsed = urlsplit(candidate)
    if parsed.scheme or parsed.netloc or ":" in parsed.path:
        raise AppError(
            status_code=HTTPStatus.BAD_REQUEST,
            code="VALIDATION_ERROR",
            message="Đường dẫn chuyển hướng không hợp lệ.",
        )
    return candidate


def _clean_display_name(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = _CONTROL_CHARS_RE.sub(" ", raw).strip()
    cleaned = " ".join(cleaned.split())
    if not cleaned:
        return None
    return cleaned[:120]


class OAuthService:
    """Orchestrates Google OIDC & Facebook Graph OAuth PKCE flows without HTTP coupling."""

    def __init__(
        self,
        *,
        settings: Settings,
        redis: Redis,
        rate_limiter: AuthRateLimiter,
        client: OAuthProviderClient,
        auth_service: AuthService,
        audit: AuditService,
        users: UserRepository | None = None,
        identities: OAuthIdentityRepository | None = None,
        system_settings: SystemSettingsRepository | None = None,
    ) -> None:
        self._settings = settings
        self._redis = redis
        self._rate_limiter = rate_limiter
        self._client = client
        self._auth = auth_service
        self._audit = audit
        self._users = users or UserRepository()
        self._identities = identities or OAuthIdentityRepository()
        self._system_settings = system_settings or SystemSettingsRepository()
        self._fernet = _derive_tx_fernet(settings)

    async def dispatch_emails(self, emails: tuple[OutgoingEmail, ...]) -> None:
        """Forward queued login alert emails to AuthService mailer dispatcher."""
        await self._auth.dispatch_emails(emails)

    def _is_provider_enabled(self, provider: OAuthProviderName) -> bool:
        if provider == "google":
            return self._settings.oauth_google_enabled()
        return self._settings.oauth_facebook_enabled()

    def _ensure_provider_enabled(self, provider: OAuthProviderName) -> None:
        if not self._is_provider_enabled(provider):
            raise AppError(
                status_code=HTTPStatus.SERVICE_UNAVAILABLE,
                code="OAUTH_PROVIDER_DISABLED",
                message="Nhà cung cấp đăng nhập này chưa được cấu hình.",
            )

    def _resolve_redirect_uri(self, provider: OAuthProviderName, override: str | None) -> str:
        canonical = (
            f"{self._settings.public_origin.rstrip('/')}/api/v1/auth/oauth/{provider}/callback"
        )
        candidate = override.strip() if override is not None and override.strip() else canonical
        allowed = self._settings.allowed_oauth_redirect_uris()
        if candidate not in allowed:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="VALIDATION_ERROR",
                message="Địa chỉ callback OAuth không nằm trong danh sách cho phép.",
            )
        return candidate

    async def _enforce_oauth_ip_limit(self, *, namespace: str, ctx: RequestContext) -> None:
        result = await self._rate_limiter.check_rate_limit(
            namespace=namespace,
            identifier=ctx.ip_address or "unknown",
            limit=self._settings.auth_oauth_ip_limit,
            window_seconds=self._settings.auth_login_window_seconds,
        )
        if not result.allowed:
            raise AppError(
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Quá nhiều yêu cầu, vui lòng thử lại sau.",
                headers={"Retry-After": str(result.retry_after_seconds)},
            )

    async def _create_transaction(
        self,
        *,
        provider: OAuthProviderName,
        intent: Literal["login", "link"],
        link_user_id: uuid.UUID | None,
        next_path: str,
        redirect_uri: str,
        locale: str,
    ) -> OAuthStartResult:
        state = secrets.token_urlsafe(32)
        nonce = secrets.token_urlsafe(32)
        code_verifier, code_challenge = generate_pkce_pair()
        ttl = self._settings.oauth_tx_ttl_seconds
        tx = _OAuthRedisTx(
            state=state,
            provider=provider,
            intent=intent,
            link_user_id=link_user_id,
            nonce=nonce,
            code_verifier=code_verifier,
            redirect_uri=redirect_uri,
            next_path=next_path,
            locale=normalize_locale(locale),
            expires_at_ts=int(time.time()) + ttl,
        )
        encrypted_tx = self._fernet.encrypt(tx.model_dump_json().encode("utf-8")).decode("ascii")
        await self._redis.set(
            _tx_redis_key(self._settings, state),
            encrypted_tx,
            ex=ttl,
        )

        cookie_binding = _OAuthCookieBinding(
            state=state,
            provider=provider,
            intent=intent,
            link_user_id=link_user_id,
        )
        sealed_cookie = self._fernet.encrypt(
            cookie_binding.model_dump_json().encode("utf-8")
        ).decode("ascii")
        authorize_url = self._client.build_authorize_url(
            provider=provider,
            redirect_uri=redirect_uri,
            state=state,
            nonce=nonce,
            code_challenge=code_challenge,
        )
        return OAuthStartResult(
            authorize_url=authorize_url,
            sealed_cookie=sealed_cookie,
            cookie_max_age=ttl,
        )

    def _error_redirect_url(
        self,
        *,
        provider: OAuthProviderName,
        error_code: str,
        next_path: str | None = None,
    ) -> str:
        base = f"{self._settings.public_origin.rstrip('/')}/oauth/callback"
        query = f"provider={quote(provider, safe='')}&error={quote(error_code, safe='')}"
        if next_path is not None:
            query += f"&next={quote(next_path, safe='')}"
        return f"{base}?{query}"

    def _success_redirect_url(
        self,
        *,
        provider: OAuthProviderName,
        status: Literal["ok", "linked"],
        next_path: str,
    ) -> str:
        base = f"{self._settings.public_origin.rstrip('/')}/oauth/callback"
        return (
            f"{base}?provider={quote(provider, safe='')}"
            f"&status={status}&next={quote(next_path, safe='')}"
        )

    async def start_login(
        self,
        *,
        provider: OAuthProviderName,
        next_path: str | None,
        redirect_uri: str | None,
        locale: str | None,
        ctx: RequestContext,
    ) -> OAuthStartResult:
        """Initiate unauthenticated OAuth PKCE login/signup flow."""
        await self._enforce_oauth_ip_limit(namespace="oauth_start_ip", ctx=ctx)
        self._ensure_provider_enabled(provider)
        safe_next = sanitize_next_path(next_path, default="/dashboard")
        safe_redirect_uri = self._resolve_redirect_uri(provider, redirect_uri)
        return await self._create_transaction(
            provider=provider,
            intent="login",
            link_user_id=None,
            next_path=safe_next,
            redirect_uri=safe_redirect_uri,
            locale=locale or ctx.locale,
        )

    async def start_link(
        self,
        session: AsyncSession,
        *,
        user: User,
        provider: OAuthProviderName,
        next_path: str | None,
        redirect_uri: str | None,
        ctx: RequestContext,
    ) -> OAuthStartResult:
        """Initiate authenticated OAuth linking flow for current user."""
        await self._enforce_oauth_ip_limit(namespace="oauth_link_ip", ctx=ctx)
        self._ensure_provider_enabled(provider)
        existing = await self._identities.get_for_user_and_provider(
            session, user_id=user.id, provider=provider
        )
        if existing is not None:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="OAUTH_ACCOUNT_IN_USE",
                message="Tài khoản của bạn đã liên kết nhà cung cấp này.",
            )
        safe_next = sanitize_next_path(next_path, default="/settings?tab=linked")
        safe_redirect_uri = self._resolve_redirect_uri(provider, redirect_uri)
        return await self._create_transaction(
            provider=provider,
            intent="link",
            link_user_id=user.id,
            next_path=safe_next,
            redirect_uri=safe_redirect_uri,
            locale=user.locale or ctx.locale,
        )

    def _decode_cookie(
        self, cookie_raw: str | None, *, provider: OAuthProviderName, state: str | None
    ) -> _OAuthCookieBinding | None:
        if not cookie_raw or not state:
            return None
        try:
            plaintext = self._fernet.decrypt(
                cookie_raw.encode("ascii"), ttl=self._settings.oauth_tx_ttl_seconds
            )
            binding = _OAuthCookieBinding.model_validate_json(plaintext.decode("utf-8"))
        except (InvalidToken, ValueError):
            return None
        if binding.provider != provider or not constant_time_equals(binding.state, state):
            return None
        return binding

    async def _consume_redis_tx(
        self, *, state: str, binding: _OAuthCookieBinding
    ) -> _OAuthRedisTx | None:
        raw = await self._redis.getdel(_tx_redis_key(self._settings, state))
        if raw is None:
            return None
        raw_str = raw.decode("ascii") if isinstance(raw, bytes) else str(raw)
        try:
            plaintext = self._fernet.decrypt(
                raw_str.encode("ascii"), ttl=self._settings.oauth_tx_ttl_seconds
            )
            tx = _OAuthRedisTx.model_validate_json(plaintext.decode("utf-8"))
        except (InvalidToken, ValueError):
            return None
        if (
            tx.expires_at_ts < int(time.time())
            or tx.provider != binding.provider
            or tx.intent != binding.intent
            or tx.link_user_id != binding.link_user_id
            or not constant_time_equals(tx.state, binding.state)
        ):
            return None
        return tx

    async def handle_callback(
        self,
        session: AsyncSession,
        *,
        provider: OAuthProviderName,
        code: str | None,
        state: str | None,
        error: str | None,
        cookie_raw: str | None,
        ctx: RequestContext,
    ) -> OAuthCallbackResult:
        """Verify CSRF cookie + single-use Redis state, exchange code, and sign in or link."""
        rate_res = await self._rate_limiter.check_rate_limit(
            namespace="oauth_callback_ip",
            identifier=ctx.ip_address or "unknown",
            limit=self._settings.auth_oauth_ip_limit,
            window_seconds=self._settings.auth_login_window_seconds,
        )
        if not rate_res.allowed:
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(provider=provider, error_code="rate_limited")
            )
        if not self._is_provider_enabled(provider):
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(
                    provider=provider, error_code="provider_disabled"
                )
            )

        binding = self._decode_cookie(cookie_raw, provider=provider, state=state)
        if binding is None or state is None:
            if error == "access_denied":
                return OAuthCallbackResult(
                    redirect_url=self._error_redirect_url(
                        provider=provider, error_code="access_denied"
                    )
                )
            await self._record_oauth_audit(
                session,
                event_type="auth.oauth.failed",
                outcome="failure",
                ctx=ctx,
                provider=provider,
                reason="invalid_state_cookie",
            )
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(provider=provider, error_code="invalid_state")
            )

        tx = await self._consume_redis_tx(state=state, binding=binding)
        if tx is None:
            if error == "access_denied":
                return OAuthCallbackResult(
                    redirect_url=self._error_redirect_url(
                        provider=provider, error_code="access_denied"
                    )
                )
            await self._record_oauth_audit(
                session,
                event_type="auth.oauth.failed",
                outcome="failure",
                ctx=ctx,
                provider=provider,
                reason="state_missing_or_replayed",
            )
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(provider=provider, error_code="invalid_state")
            )

        link_next = tx.next_path if tx.intent == "link" else None
        if error:
            err_code = "access_denied" if error == "access_denied" else "provider_error"
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(
                    provider=provider, error_code=err_code, next_path=link_next
                )
            )

        if not code or not code.strip():
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(
                    provider=provider, error_code="provider_error", next_path=link_next
                )
            )

        try:
            profile = await self._client.exchange_and_verify(
                provider=provider,
                code=code.strip(),
                redirect_uri=tx.redirect_uri,
                code_verifier=tx.code_verifier,
                expected_nonce=tx.nonce,
            )
        except OAuthUpstreamError as exc:
            logger.warning("oauth_exchange_rejected", provider=provider, reason=exc.reason_code)
            await self._record_oauth_audit(
                session,
                event_type="auth.oauth.failed",
                outcome="failure",
                ctx=ctx,
                provider=provider,
                reason=exc.reason_code,
            )
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(
                    provider=provider, error_code="provider_error", next_path=link_next
                )
            )

        if tx.intent == "link":
            return await self._complete_link(session, tx=tx, profile=profile, ctx=ctx)
        return await self._complete_login(session, tx=tx, profile=profile, ctx=ctx)

    async def _complete_link(
        self,
        session: AsyncSession,
        *,
        tx: _OAuthRedisTx,
        profile: OAuthVerifiedProfile,
        ctx: RequestContext,
    ) -> OAuthCallbackResult:
        if tx.link_user_id is None:
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(
                    provider=tx.provider, error_code="invalid_state"
                )
            )
        user = await self._users.get_by_id(session, tx.link_user_id)
        if user is None or not user.is_active:
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(
                    provider=tx.provider, error_code="invalid_state"
                )
            )

        existing_sub = await self._identities.get_by_provider_subject(
            session, provider=tx.provider, provider_user_id=profile.subject
        )
        if existing_sub is not None:
            if existing_sub.user_id == user.id:
                return OAuthCallbackResult(
                    redirect_url=self._success_redirect_url(
                        provider=tx.provider, status="linked", next_path=tx.next_path
                    )
                )
            await self._record_oauth_audit(
                session,
                event_type="auth.oauth.link_conflict",
                outcome="blocked",
                ctx=ctx,
                provider=tx.provider,
                user_id=user.id,
            )
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(
                    provider=tx.provider,
                    error_code="already_linked",
                    next_path=tx.next_path,
                )
            )

        existing_prov = await self._identities.get_for_user_and_provider(
            session, user_id=user.id, provider=tx.provider
        )
        if existing_prov is not None:
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(
                    provider=tx.provider,
                    error_code="already_linked",
                    next_path=tx.next_path,
                )
            )

        clean_email = profile.email.strip().lower() if profile.email else None
        identity = OAuthIdentity(
            user_id=user.id,
            provider=tx.provider,
            provider_user_id=profile.subject,
            email_at_link=clean_email,
        )
        try:
            async with session.begin_nested():
                await self._identities.add(session, identity)
        except IntegrityError:
            return OAuthCallbackResult(
                redirect_url=self._error_redirect_url(
                    provider=tx.provider,
                    error_code="already_linked",
                    next_path=tx.next_path,
                )
            )

        if (
            tx.provider == "google"
            and profile.email_verified
            and clean_email == user.email.lower()
            and user.email_verified_at is None
        ):
            user.email_verified_at = datetime.now(UTC)

        await self._record_oauth_audit(
            session,
            event_type="auth.oauth.linked",
            outcome="success",
            ctx=ctx,
            provider=tx.provider,
            user_id=user.id,
            resource_id=identity.id,
        )
        return OAuthCallbackResult(
            redirect_url=self._success_redirect_url(
                provider=tx.provider, status="linked", next_path=tx.next_path
            )
        )

    async def _complete_login(
        self,
        session: AsyncSession,
        *,
        tx: _OAuthRedisTx,
        profile: OAuthVerifiedProfile,
        ctx: RequestContext,
    ) -> OAuthCallbackResult:
        clean_email = profile.email.strip().lower() if profile.email else None
        identity = await self._identities.get_by_provider_subject(
            session, provider=tx.provider, provider_user_id=profile.subject
        )

        if identity is not None:
            user = await self._users.get_by_id(session, identity.user_id)
            if user is None or not user.is_active:
                await self._record_oauth_audit(
                    session,
                    event_type="auth.oauth.failed",
                    outcome="failure",
                    ctx=ctx,
                    provider=tx.provider,
                    user_id=identity.user_id,
                    reason="account_disabled",
                )
                return OAuthCallbackResult(
                    redirect_url=self._error_redirect_url(
                        provider=tx.provider, error_code="account_disabled"
                    )
                )
            if clean_email and identity.email_at_link != clean_email:
                identity.email_at_link = clean_email
        else:
            if not clean_email:
                await self._record_oauth_audit(
                    session,
                    event_type="auth.oauth.failed",
                    outcome="failure",
                    ctx=ctx,
                    provider=tx.provider,
                    reason="email_unavailable",
                )
                return OAuthCallbackResult(
                    redirect_url=self._error_redirect_url(
                        provider=tx.provider, error_code="email_unavailable"
                    )
                )
            existing_user = await self._users.get_by_email(session, clean_email)
            if existing_user is not None:
                # Anti-takeover policy: only Google OIDC with email_verified=true auto-links.
                if tx.provider != "google" or not profile.email_verified:
                    await self._record_oauth_audit(
                        session,
                        event_type="auth.oauth.link_required",
                        outcome="blocked",
                        ctx=ctx,
                        provider=tx.provider,
                        user_id=existing_user.id,
                    )
                    return OAuthCallbackResult(
                        redirect_url=self._error_redirect_url(
                            provider=tx.provider, error_code="link_required"
                        )
                    )
                if not existing_user.is_active:
                    return OAuthCallbackResult(
                        redirect_url=self._error_redirect_url(
                            provider=tx.provider, error_code="account_disabled"
                        )
                    )
                identity = OAuthIdentity(
                    user_id=existing_user.id,
                    provider="google",
                    provider_user_id=profile.subject,
                    email_at_link=clean_email,
                )
                await self._identities.add(session, identity)
                if existing_user.email_verified_at is None:
                    existing_user.email_verified_at = datetime.now(UTC)
                await self._record_oauth_audit(
                    session,
                    event_type="auth.oauth.auto_linked",
                    outcome="success",
                    ctx=ctx,
                    provider="google",
                    user_id=existing_user.id,
                    resource_id=identity.id,
                )
                user = existing_user
            else:
                if not await self._system_settings.is_registration_enabled(session):
                    await self._record_oauth_audit(
                        session,
                        event_type="auth.oauth.registration_blocked",
                        outcome="blocked",
                        ctx=ctx,
                        provider=tx.provider,
                    )
                    return OAuthCallbackResult(
                        redirect_url=self._error_redirect_url(
                            provider=tx.provider, error_code="registration_disabled"
                        )
                    )
                now = datetime.now(UTC)
                verified_at = now if (tx.provider == "google" and profile.email_verified) else None
                new_user = User(
                    email=clean_email,
                    password_hash=None,
                    display_name=_clean_display_name(profile.display_name),
                    locale=tx.locale,
                    email_verified_at=verified_at,
                )
                try:
                    async with session.begin_nested():
                        await self._users.add(session, new_user)
                        new_identity = OAuthIdentity(
                            user_id=new_user.id,
                            provider=tx.provider,
                            provider_user_id=profile.subject,
                            email_at_link=clean_email,
                        )
                        await self._identities.add(session, new_identity)
                    user = new_user
                    await self._record_oauth_audit(
                        session,
                        event_type="auth.oauth.registered",
                        outcome="success",
                        ctx=ctx,
                        provider=tx.provider,
                        user_id=user.id,
                        resource_id=new_identity.id,
                    )
                except IntegrityError:
                    return OAuthCallbackResult(
                        redirect_url=self._error_redirect_url(
                            provider=tx.provider, error_code="link_required"
                        )
                    )

        issued = await self._auth.complete_login_session(
            session, user=user, method=tx.provider, ctx=ctx
        )
        return OAuthCallbackResult(
            redirect_url=self._success_redirect_url(
                provider=tx.provider, status="ok", next_path=tx.next_path
            ),
            issued=issued,
        )

    async def _record_oauth_audit(
        self,
        session: AsyncSession,
        *,
        event_type: str,
        outcome: Literal["success", "failure", "blocked"],
        ctx: RequestContext,
        provider: OAuthProviderName,
        user_id: uuid.UUID | None = None,
        resource_id: uuid.UUID | None = None,
        reason: str | None = None,
    ) -> None:
        meta: dict[str, object] = {"provider": provider}
        if reason is not None:
            meta["reason"] = reason
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user_id,
                event_type=event_type,
                resource_type="oauth_identity",
                resource_id=resource_id,
                outcome=outcome,
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata=meta,
            ),
        )
