"""Pydantic v2 DTOs for Phase 13 Analytics, Immutable Audit Logs, Dynamic Settings & Admin Users."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.audit import AuditLogOut

# ── Analytics Dashboard ──────────────────────────────────────────────────────


class DailyCountPoint(BaseModel):
    """Single day bucket in a timezone-aware daily submissions time series."""

    model_config = ConfigDict(extra="forbid")

    date: str
    total: int
    clean: int
    suspicious: int
    flagged: int


class ClassificationBreakdown(BaseModel):
    """Clean / Suspicious / Flagged counts computed from AI-axis thresholds (no manipulation)."""

    model_config = ConfigDict(extra="forbid")

    clean: int
    suspicious: int
    flagged: int
    unscored: int


class TopActivityItem(BaseModel):
    """Top active user or campaign summary row."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    label: str
    submissions_count: int
    flagged_count: int


class WorkspaceAnalyticsOut(BaseModel):
    """Role-scoped analytics summary for a workspace (Reviewer) or personal author view."""

    model_config = ConfigDict(extra="forbid")

    scope: Literal["workspace", "personal"]
    workspace_id: uuid.UUID | None = None
    timezone: str
    date_from: str
    date_to: str
    total_documents: int
    storage_bytes: int
    ai_classification: ClassificationBreakdown
    avg_ai_probability: float | None = None
    avg_similarity_score: float | None = None
    late_rate_pct: float
    approved_count: int
    rejected_count: int
    appealed_count: int
    avg_review_sla_hours: float | None = None
    daily_series: list[DailyCountPoint]
    top_campaigns: list[TopActivityItem]
    top_users: list[TopActivityItem]


class QueueStatsOut(BaseModel):
    """Operational metrics for one arq worker queue (`analysis` or `default`)."""

    model_config = ConfigDict(extra="forbid")

    queue_name: str
    queued: int
    running: int
    completed: int
    failed: int
    failure_rate_pct: float
    avg_duration_seconds: float | None = None


class AdminOverviewAnalyticsOut(BaseModel):
    """System-wide operational & integrity analytics for System Admins."""

    model_config = ConfigDict(extra="forbid")

    timezone: str
    date_from: str
    date_to: str
    total_users: int
    active_users: int
    total_workspaces: int
    total_campaigns: int
    total_documents: int
    storage_bytes: int
    ai_classification: ClassificationBreakdown
    daily_series: list[DailyCountPoint]
    queues: list[QueueStatsOut]
    top_workspaces: list[TopActivityItem]
    top_users: list[TopActivityItem]


# ── Audit Logs Search & Hash-Chain Verification ──────────────────────────────


class AuditLogListResponse(BaseModel):
    """Paginated immutable audit log search results."""

    model_config = ConfigDict(extra="forbid")

    items: list[AuditLogOut]
    total: int
    limit: int
    offset: int


class AuditChainVerifyResponse(BaseModel):
    """Cryptographic hash-chain integrity verification result over `audit_logs`."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    checked_count: int
    first_broken_id: uuid.UUID | None = None
    reason: str | None = None


# ── Dynamic System Settings ──────────────────────────────────────────────────


class SystemSettingItemOut(BaseModel):
    """Single dynamic setting entry with metadata."""

    model_config = ConfigDict(extra="forbid")

    key: str
    value: object
    default_value: object
    value_type: Literal["bool", "int", "str", "string_list"]
    category: Literal["registration_upload", "thresholds", "quotas_retention", "email"]
    updated_by: uuid.UUID | None = None
    updated_at: datetime | None = None


class SystemSettingsListResponse(BaseModel):
    """All dynamic system settings plus static infrastructure bounds (Nginx ceiling)."""

    model_config = ConfigDict(extra="forbid")

    nginx_max_body_mb: int
    items: list[SystemSettingItemOut]


class SystemSettingUpdateRequest(BaseModel):
    """Payload for updating a single dynamic system setting key."""

    model_config = ConfigDict(extra="forbid")

    value: object


# ── Admin User Management ────────────────────────────────────────────────────


class AdminUserItemOut(BaseModel):
    """Admin-facing user summary (never exposes password hashes or tokens)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    email: str
    display_name: str | None = None
    system_role: Literal["admin", "user"]
    is_active: bool
    email_verified_at: datetime | None = None
    locale: str
    workspace_count: int
    created_at: datetime
    last_login_at: datetime | None = None


class AdminUserListResponse(BaseModel):
    """Paginated admin user management directory."""

    model_config = ConfigDict(extra="forbid")

    items: list[AdminUserItemOut]
    total: int
    limit: int
    offset: int


class AdminUserLoginEventOut(BaseModel):
    """Sanitized login activity entry for admin review."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    method: str
    outcome: str
    device_summary: str | None = None
    region_approx: str | None = None
    is_new_device: bool
    created_at: datetime


class AdminUserActivityResponse(BaseModel):
    """User login history and active session/API key counts for admin inspection."""

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    active_sessions_count: int
    active_api_keys_count: int
    recent_logins: list[AdminUserLoginEventOut]


class AdminUserStatusUpdateRequest(BaseModel):
    """Lock or unlock a user account."""

    model_config = ConfigDict(extra="forbid")

    is_active: bool
    reason: str | None = Field(default=None, max_length=300)


class AdminUserRoleUpdateRequest(BaseModel):
    """Promote or demote a user's `system_role`."""

    model_config = ConfigDict(extra="forbid")

    system_role: Literal["admin", "user"]
    reason: str | None = Field(default=None, max_length=300)


class AdminForceLogoutResponse(BaseModel):
    """Result of forcing all active sessions/refresh tokens of a user to log out."""

    model_config = ConfigDict(extra="forbid")

    user_id: uuid.UUID
    revoked_sessions: int
