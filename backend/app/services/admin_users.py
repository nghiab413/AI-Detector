"""Layer 3: Admin User Management service with last-admin protection, revocation & audit."""

import uuid
from http import HTTPStatus
from typing import Literal, cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.domain_errors import AppError
from app.repositories.admin_repository import AdminRepository, AdminUserRow
from app.schemas.admin_analytics import (
    AdminForceLogoutResponse,
    AdminUserActivityResponse,
    AdminUserItemOut,
    AdminUserListResponse,
    AdminUserLoginEventOut,
)
from app.schemas.audit import AuditEventCreate
from app.services.audit import AuditService
from app.services.auth import RequestContext


def _map_admin_user_out(row: AdminUserRow) -> AdminUserItemOut:
    u = row.user
    return AdminUserItemOut(
        id=u.id,
        email=u.email,
        display_name=u.display_name,
        system_role=cast(Literal["admin", "user"], u.system_role),
        is_active=u.is_active,
        email_verified_at=u.email_verified_at,
        locale=u.locale,
        workspace_count=row.workspace_count,
        created_at=u.created_at,
        last_login_at=row.last_login_at,
    )


class AdminUserService:
    """Business logic for Admin user directory, lock/unlock, role change & forced logout."""

    def __init__(
        self,
        *,
        audit: AuditService,
        repo: AdminRepository | None = None,
    ) -> None:
        self._audit = audit
        self._repo = repo or AdminRepository()

    async def list_users(
        self,
        session: AsyncSession,
        *,
        search: str | None = None,
        system_role: str | None = None,
        is_active: bool | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AdminUserListResponse:
        """List users for admin console with filtering and pagination."""
        safe_limit = min(max(limit, 1), 200)
        safe_offset = max(offset, 0)
        rows, total = await self._repo.list_users_admin(
            session,
            search=search,
            system_role=system_role,
            is_active=is_active,
            limit=safe_limit,
            offset=safe_offset,
        )
        return AdminUserListResponse(
            items=[_map_admin_user_out(r) for r in rows],
            total=total,
            limit=safe_limit,
            offset=safe_offset,
        )

    async def get_user_activity(
        self, session: AsyncSession, *, user_id: uuid.UUID
    ) -> AdminUserActivityResponse:
        """Inspect recent login history and active session/API key counts for a user."""
        user = await self._repo.get_user_by_id(session, user_id=user_id)
        if user is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy người dùng.",
                message_key="RESOURCE_NOT_FOUND",
            )
        sess_cnt, key_cnt, events = await self._repo.get_user_activity_summary(
            session, user_id=user.id
        )
        return AdminUserActivityResponse(
            user_id=user.id,
            active_sessions_count=sess_cnt,
            active_api_keys_count=key_cnt,
            recent_logins=[
                AdminUserLoginEventOut(
                    id=ev.id,
                    method=ev.method,
                    outcome=ev.outcome,
                    device_summary=ev.device_summary,
                    region_approx=ev.region_approx,
                    is_new_device=ev.is_new_device,
                    created_at=ev.created_at,
                )
                for ev in events
            ],
        )

    async def set_user_status(
        self,
        session: AsyncSession,
        *,
        actor_id: uuid.UUID,
        target_user_id: uuid.UUID,
        is_active: bool,
        reason: str | None,
        ctx: RequestContext,
    ) -> tuple[AdminUserItemOut, bool]:
        """Lock or unlock a user account (returns `(user_out, should_notify_revoked)`)."""
        user = await self._repo.get_user_by_id(session, user_id=target_user_id)
        if user is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy người dùng.",
                message_key="RESOURCE_NOT_FOUND",
            )

        if not is_active:
            if user.id == actor_id:
                raise AppError(
                    status_code=HTTPStatus.CONFLICT,
                    code="LAST_ADMIN_PROTECTED",
                    message="Không thể tự khóa tài khoản quản trị của chính mình.",
                    message_key="LAST_ADMIN_PROTECTED",
                )
            if user.system_role == "admin" and user.is_active:
                active_admins = await self._repo.count_active_admins(session)
                if active_admins <= 1:
                    raise AppError(
                        status_code=HTTPStatus.CONFLICT,
                        code="LAST_ADMIN_PROTECTED",
                        message="Không thể khóa quản trị viên hoạt động cuối cùng của hệ thống.",
                        message_key="LAST_ADMIN_PROTECTED",
                    )

        before_state: dict[str, object] = {"is_active": user.is_active}
        user.is_active = is_active
        revoked_sessions = 0
        revoked_keys = 0
        if not is_active:
            revoked_sessions = await self._repo.revoke_all_user_sessions(session, user_id=user.id)
            revoked_keys = await self._repo.revoke_all_user_api_keys(session, user_id=user.id)

        await session.flush()
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor_id,
                event_type="admin.user_locked" if not is_active else "admin.user_unlocked",
                resource_type="user",
                resource_id=user.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "reason": reason or "",
                    "revoked_sessions": revoked_sessions,
                    "revoked_api_keys": revoked_keys,
                },
                before_json=before_state,
                after_json={"is_active": user.is_active},
            ),
        )
        rows, _total = await self._repo.list_users_admin(session, search=user.email, limit=5)
        matched = next((r for r in rows if r.user.id == user.id), None)
        out = (
            _map_admin_user_out(matched)
            if matched is not None
            else _map_admin_user_out(AdminUserRow(user=user, workspace_count=0, last_login_at=None))
        )
        return out, (not is_active)

    async def set_user_role(
        self,
        session: AsyncSession,
        *,
        actor_id: uuid.UUID,
        target_user_id: uuid.UUID,
        system_role: Literal["admin", "user"],
        reason: str | None,
        ctx: RequestContext,
    ) -> AdminUserItemOut:
        """Promote or demote a user's `system_role`, protecting the last active admin."""
        user = await self._repo.get_user_by_id(session, user_id=target_user_id)
        if user is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy người dùng.",
                message_key="RESOURCE_NOT_FOUND",
            )

        if user.system_role == "admin" and system_role != "admin":
            if user.id == actor_id:
                raise AppError(
                    status_code=HTTPStatus.CONFLICT,
                    code="LAST_ADMIN_PROTECTED",
                    message="Không thể tự hạ quyền quản trị của chính mình.",
                    message_key="LAST_ADMIN_PROTECTED",
                )
            if user.is_active:
                active_admins = await self._repo.count_active_admins(session)
                if active_admins <= 1:
                    raise AppError(
                        status_code=HTTPStatus.CONFLICT,
                        code="LAST_ADMIN_PROTECTED",
                        message="Không thể hạ quyền quản trị viên hoạt động cuối cùng.",
                        message_key="LAST_ADMIN_PROTECTED",
                    )

        before_state: dict[str, object] = {"system_role": user.system_role}
        user.system_role = system_role
        await session.flush()
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor_id,
                event_type="admin.user_role_updated",
                resource_type="user",
                resource_id=user.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"reason": reason or ""},
                before_json=before_state,
                after_json={"system_role": user.system_role},
            ),
        )
        rows, _total = await self._repo.list_users_admin(session, search=user.email, limit=5)
        matched = next((r for r in rows if r.user.id == user.id), None)
        return (
            _map_admin_user_out(matched)
            if matched is not None
            else _map_admin_user_out(AdminUserRow(user=user, workspace_count=0, last_login_at=None))
        )

    async def force_logout(
        self,
        session: AsyncSession,
        *,
        actor_id: uuid.UUID,
        target_user_id: uuid.UUID,
        ctx: RequestContext,
    ) -> AdminForceLogoutResponse:
        """Revoke all active refresh tokens for `target_user_id` and audit."""
        user = await self._repo.get_user_by_id(session, user_id=target_user_id)
        if user is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy người dùng.",
                message_key="RESOURCE_NOT_FOUND",
            )
        revoked = await self._repo.revoke_all_user_sessions(session, user_id=user.id)
        await self._audit.record(
            session,
            AuditEventCreate(
                actor_user_id=actor_id,
                event_type="admin.user_force_logout",
                resource_type="user",
                resource_id=user.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={"revoked_sessions": revoked},
            ),
        )
        return AdminForceLogoutResponse(user_id=user.id, revoked_sessions=revoked)
