"""Owner-scoped profile, password change, avatar upload, session & login stats service."""

import uuid
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Literal, cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import normalize_locale
from app.core.security import PasswordService, hash_refresh_token
from app.models.user import User
from app.repositories.login_event_repository import LoginEventRepository
from app.repositories.oauth_identity_repository import OAuthIdentityRepository
from app.repositories.refresh_token_repository import RefreshTokenRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.oauth import (
    LinkedOAuthAccountsResponse,
    OAuthIdentityOut,
    OAuthProviderName,
)
from app.schemas.profile import (
    ActiveSessionOut,
    ActiveSessionsResponse,
    AvatarInitRequest,
    AvatarInitResponse,
    DailyLoginBucket,
    DeviceStat,
    LoginEventOut,
    LoginMethod,
    LoginOutcome,
    LoginStatsOut,
    PaginatedLoginActivity,
    ProfileOut,
    UpdateProfileRequest,
    WeekStart,
)
from app.schemas.user import AcceptedMessageResponse
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.auth_emails import (
    OutgoingEmail,
    build_password_changed_email,
    dispatch_outgoing_emails,
    summarize_device,
)
from app.services.queue import JobQueueService
from app.services.storage import StorageService, validate_object_key
from app.services.workspace_access import WorkspaceAccessService


class ProfileService:
    """HTTP-agnostic service for authenticated user's profile, avatar, and security analytics."""

    def __init__(
        self,
        *,
        settings: Settings,
        passwords: PasswordService,
        storage: StorageService,
        audit: AuditService,
        queue: JobQueueService | None = None,
        refresh_tokens: RefreshTokenRepository | None = None,
        login_events: LoginEventRepository | None = None,
        oauth_identities: OAuthIdentityRepository | None = None,
        workspace_access: WorkspaceAccessService | None = None,
    ) -> None:
        self._settings = settings
        self._passwords = passwords
        self._storage = storage
        self._audit = audit
        self._queue = queue
        self._refresh_tokens = refresh_tokens or RefreshTokenRepository()
        self._login_events = login_events or LoginEventRepository()
        self._oauth_identities = oauth_identities or OAuthIdentityRepository()
        self._workspace_access = workspace_access or WorkspaceAccessService()

    def _sign_avatar_url(self, avatar_object_key: str | None) -> str | None:
        if not avatar_object_key:
            return None
        presigned = self._storage.create_presigned_get(
            object_key=avatar_object_key,
            download_filename="avatar.webp",
            content_type="image/webp",
            expires_in=self._settings.presign_get_ttl_seconds,
        )
        return presigned.url

    async def get_profile(self, session: AsyncSession, *, user: User) -> ProfileOut:
        """Return authenticated user's profile details, memberships, and short-lived avatar URL."""
        memberships = await self._workspace_access.list_memberships(session, user=user)
        return ProfileOut(
            id=user.id,
            email=user.email,
            role=cast(Literal["user", "admin"], user.role),
            system_role=cast(Literal["user", "admin"], user.system_role),
            display_name=user.display_name,
            bio=user.bio,
            avatar_url=self._sign_avatar_url(user.avatar_object_key),
            timezone=user.timezone,
            locale=cast(Literal["vi", "en"], normalize_locale(user.locale)),
            week_start=cast(WeekStart, user.week_start),
            email_verified_at=user.email_verified_at,
            has_password=user.password_hash is not None,
            memberships=memberships,
            created_at=user.created_at,
        )

    async def update_profile(
        self,
        session: AsyncSession,
        *,
        user: User,
        payload: UpdateProfileRequest,
        ctx: RequestContext,
    ) -> ProfileOut:
        """Update allowed profile attributes and emit privacy-safe audit log."""
        changed_fields: list[str] = []
        fields = payload.model_fields_set
        if "display_name" in fields:
            user.display_name = payload.display_name
            changed_fields.append("display_name")
        if "bio" in fields:
            user.bio = payload.bio
            changed_fields.append("bio")
        if "timezone" in fields and payload.timezone is not None:
            user.timezone = payload.timezone
            changed_fields.append("timezone")
        if "locale" in fields and payload.locale is not None:
            user.locale = normalize_locale(payload.locale)
            changed_fields.append("locale")
        if "week_start" in fields and payload.week_start is not None:
            user.week_start = payload.week_start
            changed_fields.append("week_start")

        if changed_fields:
            await self._audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=user.id,
                    event_type="profile.updated",
                    resource_type="user",
                    resource_id=user.id,
                    outcome="success",
                    request_id=ctx.request_id,
                    ip_address=ctx.ip_address,
                    metadata={"fields": changed_fields},
                ),
            )
        return await self.get_profile(session, user=user)

    async def change_password(
        self,
        session: AsyncSession,
        *,
        user: User,
        current_password: str | None,
        new_password: str,
        current_refresh_token: str | None,
        ctx: RequestContext,
    ) -> tuple[AcceptedMessageResponse, tuple[OutgoingEmail, ...]]:
        """Verify current password (when set), hash new password, and revoke other sessions."""
        if user.password_hash is not None and (
            current_password is None
            or not self._passwords.verify_password(current_password, user.password_hash)
        ):
            await self._audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=user.id,
                    event_type="auth.password.change_failed",
                    resource_type="user",
                    resource_id=user.id,
                    outcome="failure",
                    request_id=ctx.request_id,
                    ip_address=ctx.ip_address,
                ),
            )
            raise AppError(
                status_code=HTTPStatus.UNAUTHORIZED,
                code="AUTH_INVALID_CREDENTIALS",
                message="Mật khẩu hiện tại không đúng.",
            )

        keep_family_id: uuid.UUID | None = None
        if current_refresh_token:
            token_row = await self._refresh_tokens.get_by_hash(
                session, hash_refresh_token(current_refresh_token)
            )
            if token_row is not None and token_row.user_id == user.id:
                keep_family_id = token_row.family_id

        now = datetime.now(UTC)
        user.password_hash = self._passwords.hash_password(new_password)
        revoked_count = await self._refresh_tokens.revoke_other_families_for_user(
            session,
            user_id=user.id,
            keep_family_id=keep_family_id,
            revoked_at=now,
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="auth.password.changed",
                resource_type="user",
                resource_id=user.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"revoked_other_tokens": revoked_count},
            ),
        )
        mail = build_password_changed_email(
            to_email=user.email,
            public_origin=self._settings.public_origin,
            locale=user.locale,
        )
        return AcceptedMessageResponse(status="ok", message="Mật khẩu đã được cập nhật."), (mail,)

    def init_avatar_upload(self, *, user: User, payload: AvatarInitRequest) -> AvatarInitResponse:
        """Issue short-lived presigned PUT for server-generated raw avatar key (<= 2 MB)."""
        if payload.size_bytes > self._settings.avatar_max_bytes:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="INVALID_AVATAR_FILE",
                message="Ảnh đại diện vượt quá giới hạn tối đa 2 MB.",
            )
        raw_key = f"users/{user.id}/avatar/raw/{uuid.uuid4().hex}"
        presigned = self._storage.create_presigned_put(
            object_key=raw_key,
            content_type=payload.content_type,
            content_length=payload.size_bytes,
            expires_in=self._settings.presign_put_ttl_seconds,
        )
        return AvatarInitResponse(
            object_key=raw_key,
            upload_url=presigned.url,
            headers=presigned.headers,
            expires_at=presigned.expires_at,
        )

    async def complete_avatar_upload(
        self,
        session: AsyncSession,
        *,
        user: User,
        raw_object_key: str,
        ctx: RequestContext,
    ) -> tuple[AcceptedMessageResponse, str]:
        """Verify ownership and uploaded size, then return object_key to enqueue post-commit."""
        expected_prefix = f"users/{user.id}/avatar/raw/"
        try:
            safe_key = validate_object_key(raw_object_key)
        except ValueError as exc:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài nguyên.",
            ) from exc

        if not safe_key.startswith(expected_prefix):
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài nguyên.",
            )

        head = await self._storage.head_object(safe_key)
        if head is None:
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="UPLOAD_INCOMPLETE",
                message="Quá trình tải tệp lên chưa hoàn tất.",
            )
        if head.size < 100 or head.size > self._settings.avatar_max_bytes:
            await self._storage.delete_object(safe_key)
            raise AppError(
                status_code=HTTPStatus.BAD_REQUEST,
                code="INVALID_AVATAR_FILE",
                message="Ảnh đại diện không hợp lệ hoặc vượt quá giới hạn 2 MB.",
            )

        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="profile.avatar.upload_completed",
                resource_type="user",
                resource_id=user.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )
        return (
            AcceptedMessageResponse(
                status="accepted",
                message="Ảnh đại diện đang được xử lý làm sạch siêu dữ liệu.",
            ),
            safe_key,
        )

    async def enqueue_avatar_job(self, *, user_id: uuid.UUID, raw_object_key: str) -> None:
        """Dispatch uploaded raw avatar to the `analysis` worker queue post-commit."""
        if self._queue is not None:
            await self._queue.enqueue_avatar_processing(
                user_id=str(user_id),
                raw_object_key=raw_object_key,
            )

    async def dispatch_emails(self, emails: tuple[OutgoingEmail, ...]) -> None:
        """Dispatch pending security notification emails post-commit."""
        await dispatch_outgoing_emails(self._queue, emails)

    async def delete_avatar(
        self, session: AsyncSession, *, user: User, ctx: RequestContext
    ) -> None:
        """Remove active avatar object from RustFS and clear reference on User."""
        old_key = user.avatar_object_key
        user.avatar_object_key = None
        if old_key:
            await self._storage.delete_object(old_key)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="profile.avatar.deleted",
                resource_type="user",
                resource_id=user.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )

    async def list_login_activity(
        self,
        session: AsyncSession,
        *,
        user: User,
        method: LoginMethod | None = None,
        outcome: LoginOutcome | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedLoginActivity:
        """Return paginated owner-scoped login history."""
        rows, total = await self._login_events.list_scoped(
            session,
            user_id=user.id,
            method=method,
            outcome=outcome,
            limit=limit,
            offset=offset,
        )
        return PaginatedLoginActivity(
            items=[LoginEventOut.model_validate(row) for row in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_login_stats(
        self,
        session: AsyncSession,
        *,
        user: User,
        days: int = 30,
    ) -> LoginStatsOut:
        """Aggregate 30-day daily login buckets, top devices, and unusual logins."""
        now = datetime.now(UTC)
        since = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
        rows = await self._login_events.list_since_scoped(session, user_id=user.id, since=since)

        daily_counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        device_counts: Counter[str] = Counter()
        total_success = 0
        total_failed = 0
        unusual: list[LoginEventOut] = []

        for row in rows:
            day_key = row.created_at.astimezone(UTC).date().isoformat()
            if row.outcome == "success":
                daily_counts[day_key][0] += 1
                total_success += 1
                device_counts[row.device_summary or "Unknown device"] += 1
            else:
                daily_counts[day_key][1] += 1
                total_failed += 1
            if row.is_new_device or row.outcome == "locked":
                if len(unusual) < 5:
                    unusual.append(LoginEventOut.model_validate(row))

        series: list[DailyLoginBucket] = []
        for offset_days in range(days):
            day_str = (since + timedelta(days=offset_days)).date().isoformat()
            succ, fail = daily_counts.get(day_str, [0, 0])
            series.append(DailyLoginBucket(date=day_str, success=succ, failed=fail))

        top_devices = [
            DeviceStat(device_summary=dev, count=cnt) for dev, cnt in device_counts.most_common(5)
        ]
        return LoginStatsOut(
            days=days,
            total_logins=total_success,
            failed_logins=total_failed,
            unusual_logins=sum(1 for r in rows if r.is_new_device or r.outcome == "locked"),
            daily_series=series,
            top_devices=top_devices,
            recent_unusual=unusual,
        )

    async def list_active_sessions(
        self,
        session: AsyncSession,
        *,
        user: User,
        current_refresh_token: str | None,
    ) -> ActiveSessionsResponse:
        """List non-revoked, unexpired refresh token families for `user`."""
        now = datetime.now(UTC)
        current_family_id: uuid.UUID | None = None
        if current_refresh_token:
            current_row = await self._refresh_tokens.get_by_hash(
                session, hash_refresh_token(current_refresh_token)
            )
            if current_row is not None and current_row.user_id == user.id:
                current_family_id = current_row.family_id

        rows = await self._refresh_tokens.list_active_sessions_for_user(
            session, user_id=user.id, now=now
        )
        items = [
            ActiveSessionOut(
                family_id=row.family_id,
                device_summary=summarize_device(row.user_agent_short),
                user_agent_short=row.user_agent_short,
                created_at=row.created_at,
                expires_at=row.expires_at,
                is_current=(current_family_id == row.family_id),
            )
            for row in rows
        ]
        return ActiveSessionsResponse(items=items, current_family_id=current_family_id)

    async def revoke_session(
        self,
        session: AsyncSession,
        *,
        user: User,
        family_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Revoke one active refresh-token family strictly owned by `user` (404 on IDOR)."""
        revoked = await self._refresh_tokens.revoke_family_for_user(
            session,
            user_id=user.id,
            family_id=family_id,
            revoked_at=datetime.now(UTC),
        )
        if revoked == 0:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài nguyên.",
            )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="auth.session.revoked",
                resource_type="session",
                resource_id=family_id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
            ),
        )

    async def list_linked_oauth_accounts(
        self, session: AsyncSession, *, user: User
    ) -> LinkedOAuthAccountsResponse:
        """List OAuth providers linked to `user` and whether unlinking is permitted."""
        rows = await self._oauth_identities.list_for_user(session, user_id=user.id)
        has_password = user.password_hash is not None
        auth_method_count = (1 if has_password else 0) + len(rows)
        can_unlink = auth_method_count > 1
        items = [
            OAuthIdentityOut(
                provider=cast(OAuthProviderName, row.provider),
                email_at_link=row.email_at_link,
                created_at=row.created_at,
            )
            for row in rows
        ]
        return LinkedOAuthAccountsResponse(
            items=items,
            has_password=has_password,
            can_unlink=can_unlink,
        )

    async def unlink_oauth_account(
        self,
        session: AsyncSession,
        *,
        user: User,
        provider: OAuthProviderName,
        ctx: RequestContext,
    ) -> None:
        """Unlink `provider` from `user`, preventing lockout when it is the last auth method."""
        rows = await self._oauth_identities.list_for_user(session, user_id=user.id)
        target = next((row for row in rows if row.provider == provider), None)
        if target is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy liên kết đăng nhập này.",
            )
        auth_method_count = (1 if user.password_hash is not None else 0) + len(rows)
        if auth_method_count <= 1:
            raise AppError(
                status_code=HTTPStatus.CONFLICT,
                code="LAST_AUTH_METHOD",
                message="Không thể hủy phương thức đăng nhập duy nhất.",
            )
        await self._oauth_identities.delete_for_user_and_provider(
            session, user_id=user.id, provider=provider
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=user.id,
                event_type="auth.oauth.unlinked",
                resource_type="oauth_identity",
                resource_id=target.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"provider": provider},
            ),
        )
