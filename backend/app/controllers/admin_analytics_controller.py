"""Layer 2: Controller for Phase 13 Analytics, Audit Logs, Dynamic Settings & Admin Users."""

import uuid
from datetime import datetime

import structlog
from fastapi import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import audited
from app.core.policy import AccessScope
from app.schemas.admin_analytics import (
    AdminForceLogoutResponse,
    AdminOverviewAnalyticsOut,
    AdminUserActivityResponse,
    AdminUserItemOut,
    AdminUserListResponse,
    AdminUserRoleUpdateRequest,
    AdminUserStatusUpdateRequest,
    AuditChainVerifyResponse,
    AuditLogListResponse,
    SystemSettingItemOut,
    SystemSettingsListResponse,
    SystemSettingUpdateRequest,
    WorkspaceAnalyticsOut,
)
from app.services.admin_users import AdminUserService
from app.services.analytics import AnalyticsService
from app.services.audit import AuditService
from app.services.auth import RequestContext
from app.services.realtime import RealtimePublisher
from app.services.system_settings import SystemSettingsService

logger = structlog.get_logger(__name__)


class AdminAnalyticsController:
    """Orchestrate transactions, Redis invalidation, SSE revocation & services for Phase 13."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        analytics: AnalyticsService,
        audit: AuditService,
        system_settings: SystemSettingsService,
        admin_users: AdminUserService,
        realtime: RealtimePublisher | None = None,
    ) -> None:
        self._session = session
        self._analytics = analytics
        self._audit = audit
        self._system_settings = system_settings
        self._admin_users = admin_users
        self._realtime = realtime

    # ── Analytics ────────────────────────────────────────────────────────

    async def get_personal_analytics(
        self,
        *,
        scope: AccessScope,
        date_from: str | None,
        date_to: str | None,
        tz: str | None,
    ) -> WorkspaceAnalyticsOut:
        return await self._analytics.get_workspace_or_personal_analytics(
            self._session,
            workspace_id=None,
            owner_id=scope.actor_id,
            date_from=date_from,
            date_to=date_to,
            tz_name=tz,
        )

    async def get_workspace_analytics(
        self,
        *,
        scope: AccessScope,
        date_from: str | None,
        date_to: str | None,
        tz: str | None,
    ) -> WorkspaceAnalyticsOut:
        return await self._analytics.get_workspace_or_personal_analytics(
            self._session,
            workspace_id=scope.workspace_id,
            owner_id=None,
            date_from=date_from,
            date_to=date_to,
            tz_name=tz,
        )

    async def get_admin_overview(
        self,
        *,
        date_from: str | None,
        date_to: str | None,
        tz: str | None,
    ) -> AdminOverviewAnalyticsOut:
        return await self._analytics.get_admin_overview(
            self._session,
            date_from=date_from,
            date_to=date_to,
            tz_name=tz,
        )

    # ── Audit Logs ───────────────────────────────────────────────────────

    async def list_workspace_audit_logs(
        self,
        *,
        scope: AccessScope,
        event_type: str | None,
        outcome: str | None,
        date_from: datetime | None,
        date_to: datetime | None,
        limit: int,
        offset: int,
    ) -> AuditLogListResponse:
        return await self._audit.search_logs(
            self._session,
            workspace_id=scope.workspace_id,
            event_type=event_type,
            outcome=outcome,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )

    async def list_admin_audit_logs(
        self,
        *,
        workspace_id: uuid.UUID | None,
        actor_user_id: uuid.UUID | None,
        event_type: str | None,
        resource_type: str | None,
        outcome: str | None,
        date_from: datetime | None,
        date_to: datetime | None,
        limit: int,
        offset: int,
    ) -> AuditLogListResponse:
        return await self._audit.search_logs(
            self._session,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type=event_type,
            resource_type=resource_type,
            outcome=outcome,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )

    async def verify_audit_chain(self, *, limit: int) -> AuditChainVerifyResponse:
        return await self._audit.verify_hash_chain(self._session, limit=limit)

    async def export_admin_audit_csv(
        self,
        *,
        workspace_id: uuid.UUID | None,
        event_type: str | None,
        outcome: str | None,
        date_from: datetime | None,
        date_to: datetime | None,
    ) -> Response:
        csv_bytes = await self._audit.export_logs_csv(
            self._session,
            workspace_id=workspace_id,
            event_type=event_type,
            outcome=outcome,
            date_from=date_from,
            date_to=date_to,
        )
        return Response(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="aidetector-audit-logs.csv"',
                "Cache-Control": "no-store, private",
            },
        )

    # ── Dynamic System Settings ──────────────────────────────────────────

    async def list_settings(self) -> SystemSettingsListResponse:
        return await self._system_settings.list_settings(self._session)

    @audited("admin.setting_updated", resource_type="system_setting")
    async def update_setting(
        self,
        *,
        scope: AccessScope,
        key: str,
        payload: SystemSettingUpdateRequest,
        ctx: RequestContext,
    ) -> SystemSettingItemOut:
        try:
            item = await self._system_settings.update_setting(
                self._session,
                actor_id=scope.actor_id,
                key=key,
                raw_value=payload.value,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        await self._system_settings.invalidate_cache_and_broadcast(key=key)
        return item

    # ── Admin User Management ────────────────────────────────────────────

    async def list_users(
        self,
        *,
        search: str | None,
        system_role: str | None,
        is_active: bool | None,
        limit: int,
        offset: int,
    ) -> AdminUserListResponse:
        return await self._admin_users.list_users(
            self._session,
            search=search,
            system_role=system_role,
            is_active=is_active,
            limit=limit,
            offset=offset,
        )

    async def get_user_activity(self, *, user_id: uuid.UUID) -> AdminUserActivityResponse:
        return await self._admin_users.get_user_activity(self._session, user_id=user_id)

    @audited("admin.user_status_updated", resource_type="user")
    async def update_user_status(
        self,
        *,
        scope: AccessScope,
        user_id: uuid.UUID,
        payload: AdminUserStatusUpdateRequest,
        ctx: RequestContext,
    ) -> AdminUserItemOut:
        try:
            user_out, should_notify = await self._admin_users.set_user_status(
                self._session,
                actor_id=scope.actor_id,
                target_user_id=user_id,
                is_active=payload.is_active,
                reason=payload.reason,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        if should_notify and self._realtime is not None:
            try:
                await self._realtime.publish_to_users(
                    [user_id],
                    event_type="auth.revoked",
                    data={"reason": "account_locked"},
                )
            except Exception:
                logger.warning("admin_lock_sse_publish_failed", user_id=str(user_id))
        return user_out

    @audited("admin.user_role_updated", resource_type="user")
    async def update_user_role(
        self,
        *,
        scope: AccessScope,
        user_id: uuid.UUID,
        payload: AdminUserRoleUpdateRequest,
        ctx: RequestContext,
    ) -> AdminUserItemOut:
        try:
            user_out = await self._admin_users.set_user_role(
                self._session,
                actor_id=scope.actor_id,
                target_user_id=user_id,
                system_role=payload.system_role,
                reason=payload.reason,
                ctx=ctx,
            )
            await self._session.commit()
            return user_out
        except Exception:
            await self._session.rollback()
            raise

    @audited("admin.user_force_logout", resource_type="user")
    async def force_logout_user(
        self,
        *,
        scope: AccessScope,
        user_id: uuid.UUID,
        ctx: RequestContext,
    ) -> AdminForceLogoutResponse:
        try:
            resp = await self._admin_users.force_logout(
                self._session,
                actor_id=scope.actor_id,
                target_user_id=user_id,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        if self._realtime is not None:
            try:
                await self._realtime.publish_to_users(
                    [user_id],
                    event_type="auth.revoked",
                    data={"reason": "force_logout"},
                )
            except Exception:
                logger.warning("admin_force_logout_sse_failed", user_id=str(user_id))
        return resp
