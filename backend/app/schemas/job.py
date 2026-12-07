"""Pydantic v2 schemas for background `jobs` tracking, cancel, retry & manual scan."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

JobQueueLiteral = Literal["analysis", "default"]
JobStatusLiteral = Literal["queued", "running", "completed", "failed", "cancelled"]
JobTypeLiteral = Literal[
    "validate",
    "scan",
    "rescan",
    "similarity",
    "export",
    "webhook",
    "purge",
    "digest",
]


class JobOut(BaseModel):
    """Serialized job status DTO (omits internal secrets)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    queue_name: JobQueueLiteral
    job_type: str
    workspace_id: uuid.UUID | None
    created_by: uuid.UUID
    resource_type: str
    resource_id: uuid.UUID | None
    status: JobStatusLiteral
    progress: int = Field(ge=0, le=100)
    attempts: int
    max_attempts: int
    dead_lettered: bool
    cancel_requested: bool
    error_code: str | None = None
    error_message: str | None = None
    payload_json: dict[str, object] = Field(default_factory=dict)
    result_json: dict[str, object] | None = None
    next_retry_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class PaginatedJobs(BaseModel):
    """Paginated background jobs response."""

    model_config = ConfigDict(extra="forbid")

    items: list[JobOut]
    total: int
    limit: int
    offset: int


class JobActionResponse(BaseModel):
    """Outcome of job cancel or retry mutation."""

    model_config = ConfigDict(extra="forbid")

    job: JobOut
    message: str


class ManualScanTriggerOut(BaseModel):
    """Outcome of manually triggering a document scan job."""

    model_config = ConfigDict(extra="forbid")

    job: JobOut
    document_id: uuid.UUID
    version_id: uuid.UUID
