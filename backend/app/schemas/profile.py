"""Pydantic v2 schemas for Phase 3 user profile, avatar upload, password change, & security log."""

import uuid
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.security import is_common_password
from app.schemas.user import WorkspaceMembershipSummary, sanitize_profile_text

WeekStart = Literal["auto", "monday", "sunday"]
LoginMethod = Literal["password", "google", "facebook"]
LoginOutcome = Literal["success", "failed", "locked"]


def _check_no_null(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Null bytes are not allowed.")
    return value


class ProfileOut(BaseModel):
    """Authenticated user's profile and regional settings DTO."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    email: EmailStr
    role: Literal["user", "admin"]
    system_role: Literal["user", "admin"] = "user"
    display_name: str | None = None
    bio: str | None = None
    avatar_url: str | None = None
    timezone: str = "Asia/Ho_Chi_Minh"
    locale: Literal["vi", "en"] = "vi"
    week_start: WeekStart = "auto"
    email_verified_at: datetime | None = None
    has_password: bool = True
    memberships: list[WorkspaceMembershipSummary] = Field(default_factory=list)
    created_at: datetime


class UpdateProfileRequest(BaseModel):
    """Input schema for `PATCH /api/v1/me/profile`."""

    model_config = ConfigDict(extra="forbid")

    display_name: str | None = Field(default=None, max_length=120)
    bio: str | None = Field(default=None, max_length=500)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)
    locale: Literal["vi", "en"] | None = None
    week_start: WeekStart | None = None

    @field_validator("display_name", mode="after")
    @classmethod
    def clean_display_name(cls, value: str | None) -> str | None:
        """Sanitize display name and reject null bytes."""
        if value is None:
            return None
        _check_no_null(value)
        return sanitize_profile_text(value, max_len=120)

    @field_validator("bio", mode="after")
    @classmethod
    def clean_bio(cls, value: str | None) -> str | None:
        """Sanitize bio and strip control characters."""
        if value is None:
            return None
        _check_no_null(value)
        return sanitize_profile_text(value, max_len=500)

    @field_validator("timezone", mode="after")
    @classmethod
    def validate_timezone(cls, value: str | None) -> str | None:
        """Validate strict IANA timezone identifier via ZoneInfo."""
        if value is None:
            return None
        _check_no_null(value)
        cleaned = value.strip()
        try:
            ZoneInfo(cleaned)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("Invalid IANA timezone identifier.") from exc
        return cleaned


class ChangePasswordRequest(BaseModel):
    """Input schema for `POST /api/v1/me/password`."""

    model_config = ConfigDict(extra="forbid")

    current_password: str | None = Field(default=None, min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("current_password", mode="after")
    @classmethod
    def clean_current(cls, value: str | None) -> str | None:
        """Reject null bytes in current password when provided."""
        if value is None:
            return None
        return _check_no_null(value)

    @field_validator("new_password", mode="after")
    @classmethod
    def validate_new(cls, value: str) -> str:
        """Enforce strong password rules without stripping whitespace."""
        _check_no_null(value)
        if is_common_password(value):
            raise ValueError(
                "Mật khẩu quá phổ biến hoặc quá đơn giản, vui lòng chọn mật khẩu mạnh hơn."
            )
        return value


class AvatarInitRequest(BaseModel):
    """Request schema to obtain a short-lived presigned PUT for avatar upload (<= 2 MB)."""

    model_config = ConfigDict(extra="forbid")

    content_type: Literal["image/jpeg", "image/png", "image/webp"]
    size_bytes: int = Field(ge=100, le=2_097_152)


class AvatarInitResponse(BaseModel):
    """Presigned upload instructions for client direct-to-RustFS avatar upload."""

    model_config = ConfigDict(extra="forbid")

    object_key: str
    upload_url: str
    method: Literal["PUT"] = "PUT"
    headers: dict[str, str]
    expires_at: datetime


class AvatarCompleteRequest(BaseModel):
    """Confirm completion of a presigned avatar upload to enqueue EXIF-stripping processing."""

    model_config = ConfigDict(extra="forbid")

    object_key: str = Field(min_length=12, max_length=256)

    @field_validator("object_key", mode="after")
    @classmethod
    def validate_key(cls, value: str) -> str:
        """Reject traversal, backslashes, or null bytes early."""
        _check_no_null(value)
        cleaned = value.strip()
        if "\\" in cleaned or ".." in cleaned or not cleaned.startswith("users/"):
            raise ValueError("Invalid avatar object key.")
        return cleaned


class LoginEventOut(BaseModel):
    """Public privacy-safe login activity record (no raw IP exposed)."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    email_masked: str
    method: LoginMethod
    outcome: LoginOutcome
    region_approx: str | None = None
    device_summary: str | None = None
    user_agent_short: str | None = None
    is_new_device: bool
    created_at: datetime


class PaginatedLoginActivity(BaseModel):
    """Paginated owner-scoped authentication history."""

    model_config = ConfigDict(extra="forbid")

    items: list[LoginEventOut]
    total: int
    limit: int
    offset: int


class DailyLoginBucket(BaseModel):
    """Single calendar day counts in the 30-day login chart."""

    model_config = ConfigDict(extra="forbid")

    date: str
    success: int
    failed: int


class DeviceStat(BaseModel):
    """Aggregated device frequency item for the last 30 days."""

    model_config = ConfigDict(extra="forbid")

    device_summary: str
    count: int


class LoginStatsOut(BaseModel):
    """Aggregated 30-day login analytics for user's S02 Security dashboard."""

    model_config = ConfigDict(extra="forbid")

    days: int = 30
    total_logins: int
    failed_logins: int
    unusual_logins: int
    daily_series: list[DailyLoginBucket]
    top_devices: list[DeviceStat]
    recent_unusual: list[LoginEventOut]


class ActiveSessionOut(BaseModel):
    """Single active refresh-token family session."""

    model_config = ConfigDict(extra="forbid")

    family_id: uuid.UUID
    device_summary: str | None = None
    user_agent_short: str | None = None
    created_at: datetime
    expires_at: datetime
    is_current: bool = False


class ActiveSessionsResponse(BaseModel):
    """Active sessions list for the authenticated user."""

    model_config = ConfigDict(extra="forbid")

    items: list[ActiveSessionOut]
    current_family_id: uuid.UUID | None = None
