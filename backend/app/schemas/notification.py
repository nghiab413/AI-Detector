"""Pydantic v2 schemas for in-app Notifications and Email Digest preferences (Phase 8)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EmailModeLiteral = Literal["immediate", "daily_digest", "off"]


class NotificationOut(BaseModel):
    """Serialized in-app notification DTO."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    user_id: uuid.UUID
    workspace_id: uuid.UUID | None
    event_type: str
    title: str
    body: str
    link_path: str | None
    metadata_json: dict[str, object] = Field(default_factory=dict)
    read_at: datetime | None
    created_at: datetime


class PaginatedNotifications(BaseModel):
    """Paginated notifications response including caller's total unread count."""

    model_config = ConfigDict(extra="forbid")

    items: list[NotificationOut]
    total: int
    unread_count: int
    limit: int
    offset: int


class MarkNotificationReadOut(BaseModel):
    """Response after marking one notification read."""

    model_config = ConfigDict(extra="forbid")

    notification: NotificationOut
    unread_count: int


class ReadAllNotificationsRequest(BaseModel):
    """Optional workspace scope filter when marking all unread notifications read."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID | None = None


class ReadAllNotificationsOut(BaseModel):
    """Response after marking caller notifications read."""

    model_config = ConfigDict(extra="forbid")

    updated_count: int
    unread_count: int


class NotificationPrefsOut(BaseModel):
    """Typed user notification & email digest preferences (`security_alerts` locked True)."""

    model_config = ConfigDict(extra="forbid")

    email_mode: EmailModeLiteral = "immediate"
    analysis_completed: bool = True
    review_decided: bool = True
    submission_flagged: bool = True
    campaign_schedule: bool = True
    invites: bool = True
    large_document: bool = True
    security_alerts: Literal[True] = True


class NotificationPrefsUpdateRequest(BaseModel):
    """Partial update payload for user notification preferences (`security_alerts` immutable)."""

    model_config = ConfigDict(extra="forbid")

    email_mode: EmailModeLiteral | None = None
    analysis_completed: bool | None = None
    review_decided: bool | None = None
    submission_flagged: bool | None = None
    campaign_schedule: bool | None = None
    invites: bool | None = None
    large_document: bool | None = None
