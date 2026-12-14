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


class RegisterRequest(BaseModel):
    """Input schema for account registration."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr = Field(max_length=320)
    password: str = Field(min_length=12, max_length=128)

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        """Normalize email to trimmed lowercase."""
        return value.strip().lower()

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
    """Input schema requiring password confirmation before account deletion."""

    model_config = ConfigDict(extra="forbid")

    password: str = Field(min_length=1, max_length=128)

    @field_validator("password", mode="after")
    @classmethod
    def validate_password_no_null(cls, value: str) -> str:
        """Reject null bytes."""
        return _reject_null_byte(value)


class ChangePasswordRequest(BaseModel):
    """Current-password verification plus strong replacement password."""

    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)

    @field_validator("current_password", "new_password", mode="after")
    @classmethod
    def validate_password_no_null(cls, value: str) -> str:
        """Reject null bytes in either password field."""
        return _reject_null_byte(value)

    @field_validator("new_password", mode="after")
    @classmethod
    def validate_new_password_strength(cls, value: str) -> str:
        """Apply the same strength policy used for registration."""
        if is_common_password(value):
            raise ValueError(
                "Mật khẩu quá phổ biến hoặc quá đơn giản, vui lòng chọn mật khẩu mạnh hơn."
            )
        return value


class UserPublic(BaseModel):
    """Public user DTO — never exposes password_hash or internal fields."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    role: Literal["user", "admin"]
    created_at: datetime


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
