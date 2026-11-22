"""File upload, download, and listing Pydantic v2 schemas."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

AllowedMime = Literal[
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
]
FileCategory = Literal["image", "pdf", "docx"]
FileStatus = Literal["pending", "uploaded", "validating", "ready", "rejected"]

IMAGE_MIMES: frozenset[str] = frozenset({"image/jpeg", "image/png", "image/webp"})
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_DOC_BYTES = 25 * 1024 * 1024


def category_for_mime(mime: str) -> FileCategory:
    """Map an allowlisted MIME type to its FileCategory."""
    if mime in IMAGE_MIMES:
        return "image"
    if mime == "application/pdf":
        return "pdf"
    return "docx"


class PresignUploadRequest(BaseModel):
    """Request schema to obtain a short-lived RustFS presigned upload URL."""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    content_type: AllowedMime
    size_bytes: int = Field(ge=100, le=MAX_DOC_BYTES)

    @model_validator(mode="after")
    def validate_category_size_limit(self) -> "PresignUploadRequest":
        """Enforce stricter 20 MB cap for images vs 25 MB for PDF/DOCX."""
        if self.content_type in IMAGE_MIMES and self.size_bytes > MAX_IMAGE_BYTES:
            raise ValueError("Kích thước ảnh tối đa là 20 MB.")
        return self


class PresignUploadResponse(BaseModel):
    """Presigned upload instructions (never exposes S3 credentials or internal hosts)."""

    model_config = ConfigDict(extra="forbid")

    file_id: uuid.UUID
    upload_url: str
    method: Literal["PUT"] = "PUT"
    headers: dict[str, str]
    expires_at: datetime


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


class FileDownloadUrlResponse(BaseModel):
    """Short-lived presigned download URL response."""

    model_config = ConfigDict(extra="forbid")

    download_url: str
    expires_at: datetime


class PaginatedFiles(BaseModel):
    """Paginated list of files owned by the current user."""

    model_config = ConfigDict(extra="forbid")

    items: list[FileOut]
    total: int
    limit: int
    offset: int
