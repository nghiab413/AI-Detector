"""File upload, download, and listing Pydantic v2 schemas."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

AllowedMime = Literal[
    "image/jpeg",
    "image/png",
    "image/webp",
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
]
FileCategory = Literal["image", "pdf", "docx"]
FileStatus = Literal["pending", "uploaded", "validating", "ready", "rejected"]
AiDisclosureLevel = Literal[
    "none",
    "grammar_only",
    "outline_brainstorm",
    "assisted_draft",
    "co_authored",
]
DisclosureAlignmentStatus = Literal[
    "not_disclosed",
    "pending_analysis",
    "low_confidence",
    "consistent",
    "mismatch_moderate",
    "mismatch_high",
]

IMAGE_MIMES: frozenset[str] = frozenset({"image/jpeg", "image/png", "image/webp"})
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_DOC_BYTES = 25 * 1024 * 1024


def _clean_optional_disclosure_text(value: str | None) -> str | None:
    if value is None:
        return None
    if "\x00" in value:
        raise ValueError("Null bytes are not allowed.")
    cleaned = value.strip()
    return cleaned or None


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
    ai_disclosure_level: AiDisclosureLevel | None = None
    ai_disclosure_tools: str | None = Field(default=None, max_length=200)
    ai_disclosure_note: str | None = Field(default=None, max_length=1000)

    @field_validator("ai_disclosure_tools", "ai_disclosure_note")
    @classmethod
    def _clean_disclosure_fields(cls, value: str | None) -> str | None:
        return _clean_optional_disclosure_text(value)

    @model_validator(mode="after")
    def validate_category_size_limit(self) -> "PresignUploadRequest":
        """Enforce stricter 20 MB cap for images and validate disclosure coherence."""
        if self.content_type in IMAGE_MIMES and self.size_bytes > MAX_IMAGE_BYTES:
            raise ValueError("Kích thước ảnh tối đa là 20 MB.")
        if self.ai_disclosure_level is None and (
            self.ai_disclosure_tools is not None or self.ai_disclosure_note is not None
        ):
            raise ValueError("Phải chọn mức độ khai báo AI trước khi nhập công cụ hoặc ghi chú.")
        if self.ai_disclosure_level == "none":
            self.ai_disclosure_tools = None
        return self


class UpdateFileDisclosureRequest(BaseModel):
    """Request schema for an author to declare or update AI usage on an owned file."""

    model_config = ConfigDict(extra="forbid")

    ai_disclosure_level: AiDisclosureLevel
    ai_disclosure_tools: str | None = Field(default=None, max_length=200)
    ai_disclosure_note: str | None = Field(default=None, max_length=1000)

    @field_validator("ai_disclosure_tools", "ai_disclosure_note")
    @classmethod
    def _clean_disclosure_fields(cls, value: str | None) -> str | None:
        return _clean_optional_disclosure_text(value)

    @model_validator(mode="after")
    def _normalize_none_level(self) -> "UpdateFileDisclosureRequest":
        if self.ai_disclosure_level == "none":
            self.ai_disclosure_tools = None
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
    ai_disclosure_level: AiDisclosureLevel | None = None
    ai_disclosure_tools: str | None = None
    ai_disclosure_note: str | None = None
    ai_disclosed_at: datetime | None = None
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
