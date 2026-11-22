"""Shared error and pagination Pydantic v2 schemas."""

from pydantic import BaseModel, ConfigDict, Field


class ErrorDetail(BaseModel):
    """Single field-level validation detail."""

    model_config = ConfigDict(extra="forbid")

    field: str | None = None
    message: str


class ErrorBody(BaseModel):
    """Unified safe error envelope body."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    request_id: str
    details: list[ErrorDetail] | None = None


class ErrorResponse(BaseModel):
    """Top-level error response returned by all exception handlers."""

    model_config = ConfigDict(extra="forbid")

    error: ErrorBody


class PaginationParams(BaseModel):
    """Standard bounded pagination query parameters."""

    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=10_000)
