"""Layer 1: HTTP routes for Phase 13 Analytics, Audit Logs, Dynamic Settings & Admin Users."""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response

from app.controllers.admin_analytics_controller import AdminAnalyticsController
from app.controllers.deps import (
    AccessScope,
    Permission,
    RequestContext,
    get_admin_analytics_controller,
    get_request_context,
    require,
)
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

router = APIRouter(tags=["admin-analytics-audit"])

ControllerDep = Annotated[AdminAnalyticsController, Depends(get_admin_analytics_controller)]
CtxDep = Annotated[RequestContext, Depends(get_request_context)]


# ── Analytics ────────────────────────────────────────────────────────────────


@router.get("/analytics/me", response_model=WorkspaceAnalyticsOut)
async def get_personal_analytics(
    scope: Annotated[AccessScope, Depends(require(Permission.DOCUMENT_READ))],
    controller: ControllerDep,
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    tz: str | None = Query(default=None),
) -> WorkspaceAnalyticsOut:
    """Return author-scoped personal submission analytics."""
    return await controller.get_personal_analytics(
        scope=scope, date_from=date_from, date_to=date_to, tz=tz
    )


@router.get("/analytics/workspace/{workspace_id}", response_model=WorkspaceAnalyticsOut)
async def get_workspace_analytics(
    workspace_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.ANALYTICS_WORKSPACE_READ, workspace_id_param="workspace_id")),
    ],
    controller: ControllerDep,
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    tz: str | None = Query(default=None),
) -> WorkspaceAnalyticsOut:
    """Return reviewer-scoped workspace analytics."""
    _ = workspace_id
    return await controller.get_workspace_analytics(
        scope=scope, date_from=date_from, date_to=date_to, tz=tz
    )


@router.get("/admin/analytics/overview", response_model=AdminOverviewAnalyticsOut)
async def get_admin_overview_analytics(
    _scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_ANALYTICS_READ))],
    controller: ControllerDep,
    date_from: str | None = Query(default=None),
    date_to: str | None = Query(default=None),
    tz: str | None = Query(default=None),
) -> AdminOverviewAnalyticsOut:
    """Return system-wide operational and integrity analytics for System Admins."""
    return await controller.get_admin_overview(date_from=date_from, date_to=date_to, tz=tz)


# ── Immutable Audit Logs ─────────────────────────────────────────────────────


@router.get("/workspaces/{workspace_id}/audit-logs", response_model=AuditLogListResponse)
async def list_workspace_audit_logs(
    workspace_id: uuid.UUID,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.ANALYTICS_WORKSPACE_READ, workspace_id_param="workspace_id")),
    ],
    controller: ControllerDep,
    event_type: Annotated[str | None, Query()] = None,
    outcome: Annotated[str | None, Query()] = None,
    date_from: Annotated[datetime | None, Query()] = None,
    date_to: Annotated[datetime | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditLogListResponse:
    """List immutable audit log records scoped strictly to `workspace_id`."""
    _ = workspace_id
    return await controller.list_workspace_audit_logs(
        scope=scope,
        event_type=event_type,
        outcome=outcome,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )


@router.get("/admin/audit-logs", response_model=AuditLogListResponse)
async def list_admin_audit_logs(
    _scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_AUDIT_READ))],
    controller: ControllerDep,
    workspace_id: Annotated[uuid.UUID | None, Query()] = None,
    actor_user_id: Annotated[uuid.UUID | None, Query()] = None,
    event_type: Annotated[str | None, Query()] = None,
    resource_type: Annotated[str | None, Query()] = None,
    outcome: Annotated[str | None, Query()] = None,
    date_from: Annotated[datetime | None, Query()] = None,
    date_to: Annotated[datetime | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> AuditLogListResponse:
    """Search and paginate global immutable audit logs (Admin only)."""
    return await controller.list_admin_audit_logs(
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


@router.get("/admin/audit-logs/verify-chain", response_model=AuditChainVerifyResponse)
async def verify_audit_chain(
    _scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_AUDIT_READ))],
    controller: ControllerDep,
    limit: int = Query(default=2000, ge=1, le=10000),
) -> AuditChainVerifyResponse:
    """Verify cryptographic SHA-256 hash-chain continuity across audit logs."""
    return await controller.verify_audit_chain(limit=limit)


@router.get("/admin/audit-logs/export")
async def export_admin_audit_csv(
    _scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_AUDIT_READ))],
    controller: ControllerDep,
    workspace_id: Annotated[uuid.UUID | None, Query()] = None,
    event_type: Annotated[str | None, Query()] = None,
    outcome: Annotated[str | None, Query()] = None,
    date_from: Annotated[datetime | None, Query()] = None,
    date_to: Annotated[datetime | None, Query()] = None,
) -> Response:
    """Export filtered audit logs as formula-safe UTF-8 BOM CSV."""
    return await controller.export_admin_audit_csv(
        workspace_id=workspace_id,
        event_type=event_type,
        outcome=outcome,
        date_from=date_from,
        date_to=date_to,
    )


# ── Dynamic System Settings ──────────────────────────────────────────────────


@router.get("/admin/settings", response_model=SystemSettingsListResponse)
async def list_system_settings(
    _scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_SETTINGS_MANAGE))],
    controller: ControllerDep,
) -> SystemSettingsListResponse:
    """Return all dynamic system settings and Nginx infrastructure ceiling."""
    return await controller.list_settings()


@router.patch("/admin/settings/{key}", response_model=SystemSettingItemOut)
async def update_system_setting(
    key: str,
    payload: SystemSettingUpdateRequest,
    scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_SETTINGS_MANAGE))],
    controller: ControllerDep,
    ctx: CtxDep,
) -> SystemSettingItemOut:
    """Update a dynamic system setting with strict validation, audit diff & Redis invalidation."""
    return await controller.update_setting(scope=scope, key=key, payload=payload, ctx=ctx)


# ── Admin User Management ────────────────────────────────────────────────────


@router.get("/admin/users", response_model=AdminUserListResponse)
async def list_admin_users(
    _scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_USER_MANAGE))],
    controller: ControllerDep,
    search: str | None = Query(default=None),
    system_role: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> AdminUserListResponse:
    """List and filter platform users for System Admin management."""
    return await controller.list_users(
        search=search,
        system_role=system_role,
        is_active=is_active,
        limit=limit,
        offset=offset,
    )


@router.get("/admin/users/{user_id}/activity", response_model=AdminUserActivityResponse)
async def get_admin_user_activity(
    user_id: uuid.UUID,
    _scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_USER_MANAGE))],
    controller: ControllerDep,
) -> AdminUserActivityResponse:
    """Inspect user login activity and active session/API key counts."""
    return await controller.get_user_activity(user_id=user_id)


@router.patch("/admin/users/{user_id}/status", response_model=AdminUserItemOut)
async def update_admin_user_status(
    user_id: uuid.UUID,
    payload: AdminUserStatusUpdateRequest,
    scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_USER_MANAGE))],
    controller: ControllerDep,
    ctx: CtxDep,
) -> AdminUserItemOut:
    """Lock or unlock a user account (revoking sessions/API keys & protecting last admin)."""
    return await controller.update_user_status(
        scope=scope, user_id=user_id, payload=payload, ctx=ctx
    )


@router.patch("/admin/users/{user_id}/role", response_model=AdminUserItemOut)
async def update_admin_user_role(
    user_id: uuid.UUID,
    payload: AdminUserRoleUpdateRequest,
    scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_USER_MANAGE))],
    controller: ControllerDep,
    ctx: CtxDep,
) -> AdminUserItemOut:
    """Promote or demote a user's `system_role` (protecting last active admin)."""
    return await controller.update_user_role(scope=scope, user_id=user_id, payload=payload, ctx=ctx)


@router.post("/admin/users/{user_id}/force-logout", response_model=AdminForceLogoutResponse)
async def force_logout_admin_user(
    user_id: uuid.UUID,
    scope: Annotated[AccessScope, Depends(require(Permission.ADMIN_USER_MANAGE))],
    controller: ControllerDep,
    ctx: CtxDep,
) -> AdminForceLogoutResponse:
    """Revoke all active sessions for a user immediately."""
    return await controller.force_logout_user(scope=scope, user_id=user_id, ctx=ctx)
