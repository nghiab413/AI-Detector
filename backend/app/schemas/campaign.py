"""Pydantic v2 schemas for Campaigns & File Policies (Phase 6)."""

import uuid
from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CampaignStatusLiteral = Literal["draft", "open", "closed", "archived"]
CampaignCreateStatusLiteral = Literal["draft", "open"]
CampaignColorLiteral = Literal[
    "indigo",
    "teal",
    "amber",
    "rose",
    "emerald",
    "sky",
    "violet",
    "slate",
]
AppealWindowDaysLiteral = Literal[0, 7, 14]

ALLOWED_CAMPAIGN_MIME_TYPES: tuple[str, ...] = (
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
)
_ALLOWED_MIME_SET: frozenset[str] = frozenset(ALLOWED_CAMPAIGN_MIME_TYPES)
_MIN_YEAR = 2020
_MAX_YEAR = 2100


def _reject_null_byte(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Null bytes are not allowed.")
    return value


def _validate_tz_datetime(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("Datetime must include an explicit timezone offset (UTC or Z).")
    if value.year < _MIN_YEAR or value.year > _MAX_YEAR:
        raise ValueError(f"Year must be between {_MIN_YEAR} and {_MAX_YEAR}.")
    return value


def _validate_mime_list(values: list[str]) -> list[str]:
    if not values:
        raise ValueError("At least one MIME type is required.")
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in values:
        mime = _reject_null_byte(raw).strip().lower()
        if mime not in _ALLOWED_MIME_SET:
            raise ValueError(f"Unsupported MIME type: {mime}")
        if mime not in seen:
            seen.add(mime)
            deduped.append(mime)
    return deduped


def format_campaign_etag(campaign_id: uuid.UUID, version: int) -> str:
    """Return weak HTTP ETag identifying a campaign schedule version."""
    return f'W/"campaign-{campaign_id}-v{version}"'


class CampaignCreateRequest(BaseModel):
    """Input payload for creating a submission campaign inside a workspace."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    status: CampaignCreateStatusLiteral = "draft"
    start_at: datetime
    deadline: datetime
    end_at: datetime | None = None
    allow_late_submission: bool = True
    allowed_mime_types: list[str] = Field(
        default_factory=lambda: list(ALLOWED_CAMPAIGN_MIME_TYPES),
        min_length=1,
        max_length=5,
    )
    max_file_size_mb: int = Field(default=20, ge=1, le=100)
    max_files_per_submission: int = Field(default=5, ge=1, le=20)
    allow_resubmission: bool = True
    max_resubmissions: int = Field(default=3, ge=0, le=50)
    auto_scan: bool = True
    require_ai_disclosure: bool = False
    blind_grading: bool = False
    ai_flag_threshold: int = Field(default=70, ge=0, le=100)
    similarity_flag_threshold: int = Field(default=40, ge=0, le=100)
    similarity_exclude_quotes: bool = False
    similarity_exclude_references: bool = False
    similarity_author_visible: bool = True
    appeal_window_days: AppealWindowDaysLiteral = 7
    color: CampaignColorLiteral = "indigo"

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        _reject_null_byte(value)
        collapsed = " ".join(value.split())
        if len(collapsed) < 2:
            raise ValueError("Title must have at least 2 visible characters.")
        return collapsed

    @field_validator("description")
    @classmethod
    def _clean_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_null_byte(value)
        cleaned = value.strip()
        return cleaned or None

    @field_validator("start_at", "deadline", "end_at")
    @classmethod
    def _check_dates(cls, value: datetime | None) -> datetime | None:
        return _validate_tz_datetime(value) if value is not None else None

    @field_validator("allowed_mime_types")
    @classmethod
    def _check_mimes(cls, values: list[str]) -> list[str]:
        return _validate_mime_list(values)

    @model_validator(mode="after")
    def _check_schedule_order(self) -> Self:
        resolved_end = self.end_at if self.end_at is not None else self.deadline
        self.end_at = resolved_end
        if not (self.start_at <= self.deadline <= resolved_end):
            raise ValueError("Dates must satisfy start_at <= deadline <= end_at.")
        if not self.allow_resubmission and self.max_resubmissions > 0:
            self.max_resubmissions = 0
        return self


class CampaignUpdateRequest(BaseModel):
    """Partial update payload for campaign metadata, status, schedule, or thresholds."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = Field(default=None, max_length=4000)
    status: CampaignStatusLiteral | None = None
    start_at: datetime | None = None
    deadline: datetime | None = None
    end_at: datetime | None = None
    allow_late_submission: bool | None = None
    allowed_mime_types: list[str] | None = Field(default=None, min_length=1, max_length=5)
    max_file_size_mb: int | None = Field(default=None, ge=1, le=100)
    max_files_per_submission: int | None = Field(default=None, ge=1, le=20)
    allow_resubmission: bool | None = None
    max_resubmissions: int | None = Field(default=None, ge=0, le=50)
    auto_scan: bool | None = None
    require_ai_disclosure: bool | None = None
    blind_grading: bool | None = None
    ai_flag_threshold: int | None = Field(default=None, ge=0, le=100)
    similarity_flag_threshold: int | None = Field(default=None, ge=0, le=100)
    similarity_exclude_quotes: bool | None = None
    similarity_exclude_references: bool | None = None
    similarity_author_visible: bool | None = None
    appeal_window_days: AppealWindowDaysLiteral | None = None
    color: CampaignColorLiteral | None = None

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_null_byte(value)
        collapsed = " ".join(value.split())
        if len(collapsed) < 2:
            raise ValueError("Title must have at least 2 visible characters.")
        return collapsed

    @field_validator("description")
    @classmethod
    def _clean_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_null_byte(value)
        return value.strip() or None

    @field_validator("start_at", "deadline", "end_at")
    @classmethod
    def _check_dates(cls, value: datetime | None) -> datetime | None:
        return _validate_tz_datetime(value) if value is not None else None

    @field_validator("allowed_mime_types")
    @classmethod
    def _check_mimes(cls, values: list[str] | None) -> list[str] | None:
        return _validate_mime_list(values) if values is not None else None


class CampaignOut(BaseModel):
    """Public campaign DTO returned by API endpoints (never raw ORM model)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    title: str
    description: str | None
    status: CampaignStatusLiteral
    start_at: datetime
    deadline: datetime
    end_at: datetime
    allow_late_submission: bool
    allowed_mime_types: list[str]
    max_file_size_mb: int
    max_files_per_submission: int
    allow_resubmission: bool
    max_resubmissions: int
    auto_scan: bool
    require_ai_disclosure: bool
    blind_grading: bool
    ai_flag_threshold: int
    similarity_flag_threshold: int
    similarity_exclude_quotes: bool = False
    similarity_exclude_references: bool = False
    similarity_author_visible: bool = True
    appeal_window_days: int
    color: CampaignColorLiteral
    version: int
    etag: str
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class PaginatedCampaigns(BaseModel):
    """Paginated list of workspace campaigns."""

    model_config = ConfigDict(extra="forbid")

    items: list[CampaignOut]
    total: int
    limit: int
    offset: int
