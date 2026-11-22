"""User and authentication Pydantic v2 schemas (strictly separated from ORM)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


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
    def validate_password_no_null(cls, value: str) -> str:
        """Reject null bytes without stripping leading/trailing spaces."""
        return _reject_null_byte(value)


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


class UserPublic(BaseModel):
    """Public user DTO — never exposes password_hash or internal fields."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    role: Literal["user", "admin"]
    created_at: datetime
