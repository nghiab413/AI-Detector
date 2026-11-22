"""Audit event Pydantic v2 schemas."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AuditOutcome = Literal["success", "failure", "blocked"]


class AuditEventCreate(BaseModel):
    """Internal DTO for recording a security audit event."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    actor_user_id: uuid.UUID | None = None
    event_type: str = Field(min_length=3, max_length=64)
    resource_type: str | None = Field(default=None, max_length=32)
    resource_id: uuid.UUID | None = None
    outcome: AuditOutcome
    request_id: str | None = Field(default=None, max_length=64)
    ip_address: str | None = Field(default=None, max_length=64)
    metadata: dict[str, object] = Field(default_factory=dict)


class AuditLogOut(BaseModel):
    """Sanitized representation of a persisted audit event."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    event_type: str
    resource_type: str | None
    resource_id: uuid.UUID | None
    outcome: AuditOutcome
    request_id: str | None
    ip_hash: str | None
    event_metadata: dict[str, object]
    created_at: datetime
