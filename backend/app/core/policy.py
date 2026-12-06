"""Centralized Deny-by-Default RBAC Policy Engine (docs/specs/10-rbac-policy.md).

Pure domain module — strictly HTTP-agnostic (zero FastAPI / SQLAlchemy imports).
"""

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus
from typing import Literal

from app.core.domain_errors import AppError

SystemRole = Literal["admin", "user"]
WorkspaceRole = Literal["reviewer", "author", "member", "guest"]
PermissionScope = Literal["all", "own", "public"]

_NOT_FOUND_MSG = "Không tìm thấy tài nguyên."
_FORBIDDEN_MSG = "Bạn không có quyền thực hiện thao tác này."


class Permission(StrEnum):
    """Exhaustive RBAC permission catalog matching docs/specs/10-rbac-policy.md."""

    # Self / Account
    PROFILE_READ = "profile:read"
    PROFILE_UPDATE = "profile:update"
    PROFILE_DELETE = "profile:delete"
    SESSION_MANAGE = "session:manage"

    # Workspace & Members
    WORKSPACE_LIST = "workspace:list"
    WORKSPACE_CREATE = "workspace:create"
    WORKSPACE_READ = "workspace:read"
    WORKSPACE_UPDATE = "workspace:update"
    WORKSPACE_DELETE = "workspace:delete"
    WORKSPACE_OWNER_TRANSFER = "workspace:owner_transfer"
    MEMBER_READ = "member:read"
    MEMBER_INVITE = "member:invite"
    MEMBER_MANAGE = "member:manage"

    # Campaigns & Calendar
    CAMPAIGN_READ = "campaign:read"
    CAMPAIGN_MANAGE = "campaign:manage"
    CALENDAR_READ = "calendar:read"

    # Folders & Tags
    FOLDER_READ = "folder:read"
    FOLDER_MANAGE = "folder:manage"
    TAG_READ = "tag:read"
    TAG_MANAGE = "tag:manage"

    # Documents, Files & Trash
    DOCUMENT_CREATE = "document:create"
    DOCUMENT_READ = "document:read"
    DOCUMENT_UPDATE = "document:update"
    DOCUMENT_DELETE = "document:delete"
    DOCUMENT_PURGE = "document:purge"

    # AI Analysis, Similarity, Chat & Reference Library
    ANALYSIS_CREATE = "analysis:create"
    ANALYSIS_READ = "analysis:read"
    ANALYSIS_DELETE = "analysis:delete"
    ANALYSIS_RERUN = "analysis:rerun"
    SIMILARITY_READ = "similarity:read"
    SIMILARITY_RERUN = "similarity:rerun"
    CHAT_USE = "chat:use"
    REFERENCE_READ = "reference:read"
    REFERENCE_MANAGE = "reference:manage"

    # Jobs & Notifications
    JOB_READ = "job:read"
    JOB_CANCEL = "job:cancel"
    NOTIFICATION_READ = "notification:read"

    # Review, Notes & Appeals
    REVIEW_READ = "review:read"
    REVIEW_DECIDE = "review:decide"
    NOTE_READ = "note:read"
    NOTE_CREATE = "note:create"
    APPEAL_CREATE = "appeal:create"
    APPEAL_RESOLVE = "appeal:resolve"

    # Sharing, Exports, API Keys & Webhooks
    SHARE_MANAGE = "share:manage"
    EXPORT_CREATE = "export:create"
    API_KEY_MANAGE = "api_key:manage"
    WEBHOOK_MANAGE = "webhook:manage"

    # Analytics & System Admin
    ANALYTICS_WORKSPACE_READ = "analytics:workspace:read"
    ADMIN_ANALYTICS_READ = "admin:analytics:read"
    ADMIN_USER_MANAGE = "admin:user:manage"
    ADMIN_AUDIT_READ = "admin:audit:read"
    ADMIN_SETTINGS_MANAGE = "admin:settings:manage"
    ADMIN_SUBMISSION_OVERRIDE = "admin:submission:override"


@dataclass(frozen=True, slots=True)
class AccessScope:
    """Mandatory authorization scope passed into every ScopedRepository query."""

    actor_id: uuid.UUID
    system_role: SystemRole = "user"
    workspace_id: uuid.UUID | None = None
    workspace_role: WorkspaceRole | None = None
    is_workspace_owner: bool = False
    owner_only: bool = False


@dataclass(frozen=True, slots=True)
class ActorContext:
    """Authenticated caller identity plus optional resolved workspace role and API key scopes."""

    user_id: uuid.UUID
    system_role: SystemRole = "user"
    workspace_id: uuid.UUID | None = None
    workspace_role: WorkspaceRole | None = None
    is_workspace_owner: bool = False
    api_key_scopes: frozenset[Permission] | None = None


@dataclass(frozen=True, slots=True)
class ResourceContext:
    """Target resource ownership & workspace context evaluated by `authorize()`."""

    workspace_id: uuid.UUID | None = None
    owner_id: uuid.UUID | None = None
    is_public_in_workspace: bool = True
    is_final: bool = False
    is_submission_content: bool = False


@dataclass(frozen=True, slots=True)
class AuthorizationDecision:
    """Result returned by `authorize()` when access is permitted."""

    allowed: bool
    scope: AccessScope
    audit_required: bool = False
    audit_action: str | None = None


_ADMIN_ONLY_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.ADMIN_ANALYTICS_READ,
        Permission.ADMIN_USER_MANAGE,
        Permission.ADMIN_AUDIT_READ,
        Permission.ADMIN_SETTINGS_MANAGE,
        Permission.ADMIN_SUBMISSION_OVERRIDE,
    }
)

_ADMIN_AUDITED_READ_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.DOCUMENT_READ,
        Permission.ANALYSIS_READ,
        Permission.SIMILARITY_READ,
    }
)

# Permissions granted to any authenticated active user outside a specific workspace context
_SELF_ACCOUNT_PERMISSIONS: frozenset[Permission] = frozenset(
    {
        Permission.PROFILE_READ,
        Permission.PROFILE_UPDATE,
        Permission.PROFILE_DELETE,
        Permission.SESSION_MANAGE,
        Permission.WORKSPACE_LIST,
        Permission.WORKSPACE_CREATE,
        Permission.CALENDAR_READ,
        Permission.DOCUMENT_CREATE,
        Permission.DOCUMENT_READ,
        Permission.DOCUMENT_UPDATE,
        Permission.DOCUMENT_DELETE,
        Permission.DOCUMENT_PURGE,
        Permission.ANALYSIS_CREATE,
        Permission.ANALYSIS_READ,
        Permission.ANALYSIS_DELETE,
        Permission.ANALYSIS_RERUN,
        Permission.SIMILARITY_READ,
        Permission.SIMILARITY_RERUN,
        Permission.CHAT_USE,
        Permission.JOB_READ,
        Permission.JOB_CANCEL,
        Permission.NOTIFICATION_READ,
        Permission.API_KEY_MANAGE,
    }
)

_REVIEWER_BASE: dict[Permission, PermissionScope] = {
    Permission.WORKSPACE_READ: "all",
    Permission.WORKSPACE_UPDATE: "all",
    Permission.MEMBER_READ: "all",
    Permission.MEMBER_INVITE: "all",
    Permission.MEMBER_MANAGE: "all",
    Permission.CAMPAIGN_READ: "all",
    Permission.CAMPAIGN_MANAGE: "all",
    Permission.CALENDAR_READ: "all",
    Permission.FOLDER_READ: "all",
    Permission.FOLDER_MANAGE: "all",
    Permission.TAG_READ: "all",
    Permission.TAG_MANAGE: "all",
    Permission.DOCUMENT_CREATE: "all",
    Permission.DOCUMENT_READ: "all",
    Permission.DOCUMENT_UPDATE: "all",
    Permission.DOCUMENT_DELETE: "all",
    Permission.DOCUMENT_PURGE: "all",
    Permission.ANALYSIS_CREATE: "all",
    Permission.ANALYSIS_READ: "all",
    Permission.ANALYSIS_DELETE: "all",
    Permission.ANALYSIS_RERUN: "all",
    Permission.SIMILARITY_READ: "all",
    Permission.SIMILARITY_RERUN: "all",
    Permission.CHAT_USE: "all",
    Permission.REFERENCE_READ: "all",
    Permission.REFERENCE_MANAGE: "all",
    Permission.JOB_READ: "all",
    Permission.JOB_CANCEL: "all",
    Permission.NOTIFICATION_READ: "own",
    Permission.REVIEW_READ: "all",
    Permission.REVIEW_DECIDE: "all",
    Permission.NOTE_READ: "all",
    Permission.NOTE_CREATE: "all",
    Permission.APPEAL_RESOLVE: "all",
    Permission.SHARE_MANAGE: "all",
    Permission.EXPORT_CREATE: "all",
    Permission.API_KEY_MANAGE: "own",
    Permission.WEBHOOK_MANAGE: "all",
    Permission.ANALYTICS_WORKSPACE_READ: "all",
}

_OWNER_PERMISSIONS: dict[Permission, PermissionScope] = {
    **_REVIEWER_BASE,
    Permission.WORKSPACE_DELETE: "all",
    Permission.WORKSPACE_OWNER_TRANSFER: "all",
}

_AUTHOR_PERMISSIONS: dict[Permission, PermissionScope] = {
    Permission.WORKSPACE_READ: "all",
    Permission.MEMBER_READ: "all",
    Permission.CAMPAIGN_READ: "all",
    Permission.CALENDAR_READ: "all",
    Permission.FOLDER_READ: "all",
    Permission.FOLDER_MANAGE: "own",
    Permission.TAG_READ: "all",
    Permission.DOCUMENT_CREATE: "own",
    Permission.DOCUMENT_READ: "own",
    Permission.DOCUMENT_UPDATE: "own",
    Permission.DOCUMENT_DELETE: "own",
    Permission.DOCUMENT_PURGE: "own",
    Permission.ANALYSIS_CREATE: "own",
    Permission.ANALYSIS_READ: "own",
    Permission.ANALYSIS_DELETE: "own",
    Permission.ANALYSIS_RERUN: "own",
    Permission.SIMILARITY_READ: "own",
    Permission.SIMILARITY_RERUN: "own",
    Permission.CHAT_USE: "own",
    Permission.JOB_READ: "own",
    Permission.JOB_CANCEL: "own",
    Permission.NOTIFICATION_READ: "own",
    Permission.NOTE_READ: "own",
    Permission.NOTE_CREATE: "own",
    Permission.APPEAL_CREATE: "own",
    Permission.SHARE_MANAGE: "own",
    Permission.EXPORT_CREATE: "own",
    Permission.API_KEY_MANAGE: "own",
}

_MEMBER_PERMISSIONS: dict[Permission, PermissionScope] = {
    Permission.WORKSPACE_READ: "all",
    Permission.MEMBER_READ: "all",
    Permission.CAMPAIGN_READ: "all",
    Permission.CALENDAR_READ: "all",
    Permission.FOLDER_READ: "all",
    Permission.TAG_READ: "all",
    Permission.DOCUMENT_READ: "public",
    Permission.ANALYSIS_READ: "public",
    Permission.SIMILARITY_READ: "public",
    Permission.NOTIFICATION_READ: "own",
}

_GUEST_PERMISSIONS: dict[Permission, PermissionScope] = {
    Permission.WORKSPACE_READ: "all",
    Permission.CAMPAIGN_READ: "public",
    Permission.CALENDAR_READ: "public",
    Permission.FOLDER_READ: "public",
    Permission.TAG_READ: "public",
    Permission.DOCUMENT_READ: "public",
    Permission.ANALYSIS_READ: "public",
    Permission.SIMILARITY_READ: "public",
}

WORKSPACE_ROLE_POLICY: dict[str, dict[Permission, PermissionScope]] = {
    "owner": _OWNER_PERMISSIONS,
    "reviewer": _REVIEWER_BASE,
    "author": _AUTHOR_PERMISSIONS,
    "member": _MEMBER_PERMISSIONS,
    "guest": _GUEST_PERMISSIONS,
}


def public_endpoint[F: Callable[..., object]](func: F) -> F:
    """Explicitly mark a FastAPI route handler as intentionally public (no auth permission)."""
    func._is_public_endpoint = True  # type: ignore[attr-defined]
    return func


def is_public_endpoint(func: object) -> bool:
    """Return True if a route endpoint was explicitly marked with `@public_endpoint`."""
    return bool(getattr(func, "_is_public_endpoint", False))


def effective_workspace_permissions(
    role: WorkspaceRole, *, is_owner: bool = False
) -> dict[Permission, PermissionScope]:
    """Return the exact permission map for a workspace role (deny-by-default)."""
    if is_owner and role == "reviewer":
        return WORKSPACE_ROLE_POLICY["owner"]
    return WORKSPACE_ROLE_POLICY.get(role, {})


def authorize(
    actor: ActorContext,
    permission: Permission,
    resource: ResourceContext | None = None,
) -> AuthorizationDecision:
    """Evaluate RBAC policy (deny-by-default); raise 404 on cross-tenant IDOR, 403 on role deny."""
    res = resource or ResourceContext()

    # API key scope intersection: effective <= key.scopes ∩ owner permissions
    if actor.api_key_scopes is not None and permission not in actor.api_key_scopes:
        raise AppError(
            status_code=HTTPStatus.FORBIDDEN,
            code="FORBIDDEN",
            message=_FORBIDDEN_MSG,
        )

    # 1. System-level admin permissions
    if permission in _ADMIN_ONLY_PERMISSIONS:
        if actor.system_role != "admin":
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message=_FORBIDDEN_MSG,
            )
        scope = AccessScope(
            actor_id=actor.user_id,
            system_role=actor.system_role,
            workspace_id=res.workspace_id,
            workspace_role=actor.workspace_role,
            is_workspace_owner=actor.is_workspace_owner,
            owner_only=False,
        )
        return AuthorizationDecision(
            allowed=True,
            scope=scope,
            audit_required=True,
            audit_action=f"admin.{permission.value.replace(':', '.')}",
        )

    # 2. Workspace-scoped resource authorization
    target_ws = res.workspace_id or actor.workspace_id
    if target_ws is not None:
        # Cross-workspace isolation -> 404 Not Found (anti-IDOR)
        if actor.workspace_role is None or (
            actor.workspace_id is not None and actor.workspace_id != target_ws
        ):
            if (
                actor.system_role == "admin"
                and res.is_submission_content
                and permission in _ADMIN_AUDITED_READ_PERMISSIONS
            ):
                return AuthorizationDecision(
                    allowed=True,
                    scope=AccessScope(
                        actor_id=actor.user_id,
                        system_role="admin",
                        workspace_id=target_ws,
                        owner_only=False,
                    ),
                    audit_required=True,
                    audit_action="admin.read_submission_content",
                )
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message=_NOT_FOUND_MSG,
            )

        policy_map = effective_workspace_permissions(
            actor.workspace_role, is_owner=actor.is_workspace_owner
        )
        granted_scope = policy_map.get(permission)
        if granted_scope is None:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message=_FORBIDDEN_MSG,
            )

        if granted_scope == "own":
            if res.owner_id is not None and res.owner_id != actor.user_id:
                raise AppError(
                    status_code=HTTPStatus.NOT_FOUND,
                    code="RESOURCE_NOT_FOUND",
                    message=_NOT_FOUND_MSG,
                )
            if res.is_final and permission in (
                Permission.DOCUMENT_UPDATE,
                Permission.DOCUMENT_DELETE,
                Permission.APPEAL_CREATE,
            ):
                raise AppError(
                    status_code=HTTPStatus.CONFLICT,
                    code="SUBMISSION_FINALIZED",
                    message="Bài nộp đã khóa kết quả cuối cùng và không thể chỉnh sửa.",
                )
            return AuthorizationDecision(
                allowed=True,
                scope=AccessScope(
                    actor_id=actor.user_id,
                    system_role=actor.system_role,
                    workspace_id=target_ws,
                    workspace_role=actor.workspace_role,
                    is_workspace_owner=actor.is_workspace_owner,
                    owner_only=True,
                ),
            )

        if granted_scope == "public" and not res.is_public_in_workspace:
            raise AppError(
                status_code=HTTPStatus.FORBIDDEN,
                code="FORBIDDEN",
                message=_FORBIDDEN_MSG,
            )

        return AuthorizationDecision(
            allowed=True,
            scope=AccessScope(
                actor_id=actor.user_id,
                system_role=actor.system_role,
                workspace_id=target_ws,
                workspace_role=actor.workspace_role,
                is_workspace_owner=actor.is_workspace_owner,
                owner_only=False,
            ),
        )

    # 3. Personal / self-account scope (no workspace context)
    if permission not in _SELF_ACCOUNT_PERMISSIONS:
        raise AppError(
            status_code=HTTPStatus.FORBIDDEN,
            code="FORBIDDEN",
            message=_FORBIDDEN_MSG,
        )
    if res.owner_id is not None and res.owner_id != actor.user_id:
        raise AppError(
            status_code=HTTPStatus.NOT_FOUND,
            code="RESOURCE_NOT_FOUND",
            message=_NOT_FOUND_MSG,
        )
    return AuthorizationDecision(
        allowed=True,
        scope=AccessScope(
            actor_id=actor.user_id,
            system_role=actor.system_role,
            owner_only=True,
        ),
    )
