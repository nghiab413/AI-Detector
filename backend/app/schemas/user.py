"""User and authentication Pydantic v2 schemas (strictly separated from ORM)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.security import is_common_password


def _reject_null_byte(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Giá trị không được chứa ký tự null.")
    return value


def sanitize_profile_text(value: str | None, *, max_len: int) -> str | None:
    """Strip control characters and bound profile text cleanly."""
    if value is None:
        return None
    cleaned = "".join(ch if ch.isprintable() else " " for ch in value)
    collapsed = " ".join(cleaned.split())
    return collapsed[:max_len] if collapsed else None


class RegisterRequest(BaseModel):
    """Input schema for account registration."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=320)
    password: str = Field(min_length=12, max_length=128)
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    locale: Literal["vi", "en"] | None = None

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """Normalize email to trimmed lowercase."""
        return value.strip().lower()

    @field_validator("display_name", mode="after")
    @classmethod
    def clean_display_name(cls, value: str | None) -> str | None:
        """Reject null bytes and clean control characters in display name."""
        if value is None:
            return None
        _reject_null_byte(value)
        return sanitize_profile_text(value, max_len=120)

    @field_validator("password", mode="after")
    @classmethod
    def validate_password_strength(cls, value: str) -> str:
        """Reject null bytes and weak/common passwords without stripping whitespace."""
        _reject_null_byte(value)
        if is_common_password(value):
            raise ValueError(
                "Mật khẩu quá phổ biến hoặc quá đơn giản, vui lòng chọn mật khẩu mạnh hơn."
            )
        return value


class LoginRequest(BaseModel):
    """Input schema for account login."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=320)
    password: str = Field(min_length=1, max_length=128)
    remember_device: bool = True

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """Normalize email to trimmed lowercase."""
        return value.strip().lower()

    @field_validator("password", mode="after")
    @classmethod
    def validate_password_no_null(cls, value: str) -> str:
        """Reject null bytes."""
        return _reject_null_byte(value)


class DeleteAccountRequest(BaseModel):
    """Input schema requiring password or email confirmation before account deletion."""

    model_config = ConfigDict(extra="forbid")

    password: str | None = Field(default=None, min_length=1, max_length=128)
    confirm_email: EmailStr | None = None

    @field_validator("password", mode="after")
    @classmethod
    def validate_password_no_null(cls, value: str | None) -> str | None:
        """Reject null bytes."""
        if value is None:
            return None
        return _reject_null_byte(value)


class WorkspaceMembershipSummary(BaseModel):
    """Summary of an authenticated user's membership in a workspace for UI RBAC gating."""

    model_config = ConfigDict(extra="forbid")

    workspace_id: uuid.UUID
    workspace_name: str
    workspace_slug: str
    role: Literal["reviewer", "author", "member", "guest"]
    is_owner: bool = False


class UserPublic(BaseModel):
    """Public user DTO — never exposes password_hash or internal fields."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    role: Literal["user", "admin"]
    system_role: Literal["user", "admin"] = "user"
    display_name: str | None = None
    bio: str | None = None
    avatar_url: str | None = None
    timezone: str = "Asia/Ho_Chi_Minh"
    locale: str = "vi"
    week_start: Literal["auto", "monday", "sunday"] = "auto"
    email_verified_at: datetime | None = None
    has_password: bool = True
    memberships: list[WorkspaceMembershipSummary] = Field(default_factory=list)
    created_at: datetime


class ForgotPasswordRequest(BaseModel):
    """Input schema for requesting a single-use password-reset email."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=320)

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """Normalize email to trimmed lowercase."""
        return value.strip().lower()


class ResetPasswordRequest(BaseModel):
    """Input schema confirming a single-use password-reset token and new password."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=256)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("token", mode="after")
    @classmethod
    def clean_token(cls, value: str) -> str:
        """Reject whitespace/null bytes around reset tokens."""
        _reject_null_byte(value)
        cleaned = value.strip()
        if not cleaned or len(cleaned) < 20:
            raise ValueError("Invalid token format.")
        return cleaned

    @field_validator("new_password", mode="after")
    @classmethod
    def validate_new_password(cls, value: str) -> str:
        """Enforce password complexity rules cleanly."""
        _reject_null_byte(value)
        if is_common_password(value):
            raise ValueError(
                "Mật khẩu quá phổ biến hoặc quá đơn giản, vui lòng chọn mật khẩu mạnh hơn."
            )
        return value


class ConfirmEmailVerificationRequest(BaseModel):
    """Input schema confirming an email verification token."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=20, max_length=256)

    @field_validator("token", mode="after")
    @classmethod
    def clean_token(cls, value: str) -> str:
        """Reject null bytes and malformed verification tokens."""
        _reject_null_byte(value)
        cleaned = value.strip()
        if not cleaned or len(cleaned) < 20:
            raise ValueError("Invalid token format.")
        return cleaned


class AcceptedMessageResponse(BaseModel):
    """Standard accepted status message for async email actions."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["accepted", "ok"] = "accepted"
    message: str


class RegisterResponse(BaseModel):
    """Uniform anti-enumeration registration response."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["accepted"] = "accepted"
    message: str


class AuthTokenResponse(BaseModel):
    """Access token response (refresh token is delivered strictly via HttpOnly cookie)."""

    model_config = ConfigDict(extra="forbid")

    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int
    user: UserPublic
    csrf_token: str
