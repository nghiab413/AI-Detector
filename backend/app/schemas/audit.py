"""Audit event Pydantic v2 schemas (with before/after diff and hash-chain fields)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AuditOutcome = Literal["success", "failure", "blocked"]


class AuditEventCreate(BaseModel):
    """Internal DTO for recording a security audit event."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    actor_user_id: uuid.UUID | None = None
    workspace_id: uuid.UUID | None = None
    event_type: str = Field(min_length=3, max_length=64)
    resource_type: str | None = Field(default=None, max_length=32)
    resource_id: uuid.UUID | None = None
    outcome: AuditOutcome
    request_id: str | None = Field(default=None, max_length=64)
    ip_address: str | None = Field(default=None, max_length=64)
    metadata: dict[str, object] = Field(default_factory=dict)
    before_json: dict[str, object] | None = None
    after_json: dict[str, object] | None = None


class AuditLogOut(BaseModel):
    """Sanitized representation of a persisted immutable audit event."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    workspace_id: uuid.UUID | None = None
    event_type: str
    resource_type: str | None
    resource_id: uuid.UUID | None
    outcome: AuditOutcome
    request_id: str | None
    ip_hash: str | None
    event_metadata: dict[str, object]
    before_json: dict[str, object] | None = None
    after_json: dict[str, object] | None = None
    prev_hash: str | None = None
    entry_hash: str | None = None
    created_at: datetime
