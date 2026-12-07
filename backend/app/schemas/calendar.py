"""Pydantic v2 schemas for Campaign Calendar views & ETag schedule updates (Phase 6)."""

import uuid
from datetime import datetime
from typing import Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.campaign import CampaignColorLiteral, CampaignStatusLiteral


def validate_iana_timezone(value: str) -> str:
    """Validate an IANA timezone string cleanly without unsafe fallback."""
    cleaned = value.strip()
    if not cleaned or "\x00" in cleaned or len(cleaned) > 64:
        raise ValueError("Invalid IANA timezone.")
    try:
        ZoneInfo(cleaned)
    except ZoneInfoNotFoundError as exc:
        raise ValueError("Invalid IANA timezone.") from exc
    return cleaned


def _validate_tz_aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Datetime must include timezone offset.")
    if value.year < 2020 or value.year > 2100:
        raise ValueError("Year must be between 2020 and 2100.")
    return value


class CampaignStatsSummary(BaseModel):
    """Lightweight submission/review summary counts displayed on calendar popovers."""

    model_config = ConfigDict(extra="forbid")

    total_documents: int = Field(default=0, ge=0)
    submitted_count: int = Field(default=0, ge=0)
    flagged_count: int = Field(default=0, ge=0)
    reviewed_count: int = Field(default=0, ge=0)


class CalendarEventOut(BaseModel):
    """Calendar representation of a campaign spanning start_at..end_at with deadline pin."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    workspace_name: str
    title: str
    status: CampaignStatusLiteral
    color: CampaignColorLiteral
    start_at: datetime
    deadline: datetime
    end_at: datetime
    allow_late_submission: bool
    version: int
    etag: str
    can_edit_schedule: bool
    stats: CampaignStatsSummary = Field(default_factory=CampaignStatsSummary)


class CalendarEventsResponse(BaseModel):
    """Calendar query response bounded to <= 93 days."""

    model_config = ConfigDict(extra="forbid")

    items: list[CalendarEventOut]
    start: datetime
    end: datetime
    timezone: str
    total: int


class SchedulePatchRequest(BaseModel):
    """Optimistically locked schedule update payload (`If-Match` header mandatory)."""

    model_config = ConfigDict(extra="forbid")

    start_at: datetime
    deadline: datetime
    end_at: datetime

    @field_validator("start_at", "deadline", "end_at")
    @classmethod
    def _check_dates(cls, value: datetime) -> datetime:
        return _validate_tz_aware(value)

    @model_validator(mode="after")
    def _check_order(self) -> Self:
        if not (self.start_at <= self.deadline <= self.end_at):
            raise ValueError("Dates must satisfy start_at <= deadline <= end_at.")
        return self
