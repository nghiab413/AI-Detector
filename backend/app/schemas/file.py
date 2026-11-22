"""File upload and metadata Pydantic v2 schemas."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AllowedMime = Literal[
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
]
FileCategory = Literal["image", "pdf", "docx"]
FileStatus = Literal["pending", "uploaded", "validating", "ready", "rejected"]


class PresignUploadRequest(BaseModel):
    """Request schema to obtain a short-lived RustFS presigned upload URL."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    filename: str = Field(min_length=1, max_length=255)
    content_type: AllowedMime
    size_bytes: int = Field(ge=100, le=26_214_400)


class FileOut(BaseModel):
    """Public file DTO — omits internal object_key and storage paths."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    original_filename: str
    file_category: FileCategory
    detected_mime: str | None
    actual_size: int | None
    status: FileStatus
    reject_reason: str | None
    expires_at: datetime
    created_at: datetime
