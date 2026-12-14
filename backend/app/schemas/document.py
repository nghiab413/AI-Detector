"""Pydantic v2 schemas for Folders, Tags, Documents, Versions, Clipboard & Trash (Phase 7)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.sanitize import sanitize_display_name, sanitize_filename
from app.schemas.campaign import CampaignColorLiteral
from app.schemas.file import AiDisclosureLevel, AllowedMime

MediaKindLiteral = Literal["image", "document"]
SubmissionStatusLiteral = Literal[
    "submitted",
    "scanning",
    "pending_review",
    "flagged",
    "approved",
    "rejected",
    "appealed",
]
VersionUploadStatusLiteral = Literal["pending", "uploaded", "validated", "failed"]
DocumentSortLiteral = Literal[
    "created_at_desc",
    "created_at_asc",
    "updated_at_desc",
    "title_asc",
    "title_desc",
    "size_desc",
    "size_asc",
]
ClipboardActionLiteral = Literal["copy", "move"]

_MAX_DOC_UPLOAD_BYTES = 100 * 1024 * 1024


def _reject_null_byte(value: str) -> str:
    if "\x00" in value:
        raise ValueError("Null bytes are not allowed.")
    return value


def _clean_optional_disclosure_text(value: str | None) -> str | None:
    if value is None:
        return None
    _reject_null_byte(value)
    cleaned = value.strip()
    return cleaned or None


class FolderCreateRequest(BaseModel):
    """Create a folder inside a workspace (root or under parent_id)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    parent_id: uuid.UUID | None = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        _reject_null_byte(value)
        cleaned = sanitize_display_name(value, max_len=120)
        if not cleaned:
            raise ValueError("Folder name cannot be blank.")
        return cleaned


class FolderUpdateRequest(BaseModel):
    """Rename and/or move a folder (supports explicit null `parent_id` to move to root)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str | None = Field(default=None, min_length=1, max_length=120)
    parent_id: uuid.UUID | None = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_null_byte(value)
        cleaned = sanitize_display_name(value, max_len=120)
        if not cleaned:
            raise ValueError("Folder name cannot be blank.")
        return cleaned


class FolderOut(BaseModel):
    """Serialized workspace folder DTO."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    parent_id: uuid.UUID | None
    name: str
    depth: int
    created_by: uuid.UUID
    created_at: datetime
    updated_at: datetime


class FolderListResponse(BaseModel):
    """Workspace folder list ordered by depth then name."""

    model_config = ConfigDict(extra="forbid")

    items: list[FolderOut]


class TagCreateRequest(BaseModel):
    """Create a colored label in a workspace."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=48)
    color: CampaignColorLiteral = "indigo"

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        _reject_null_byte(value)
        cleaned = sanitize_display_name(value, max_len=48)
        if not cleaned:
            raise ValueError("Tag name cannot be blank.")
        return cleaned


class TagOut(BaseModel):
    """Serialized workspace tag DTO."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    color: CampaignColorLiteral
    created_by: uuid.UUID
    created_at: datetime


class TagListResponse(BaseModel):
    """List of tags in workspace."""

    model_config = ConfigDict(extra="forbid")

    items: list[TagOut]


class DocumentUploadFileItem(BaseModel):
    """Single file descriptor inside batch upload-init request."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=255)
    filename: str = Field(min_length=1, max_length=255)
    content_type: AllowedMime
    size_bytes: int = Field(ge=16, le=_MAX_DOC_UPLOAD_BYTES)

    @field_validator("filename")
    @classmethod
    def _clean_filename(cls, value: str) -> str:
        _reject_null_byte(value)
        return sanitize_filename(value, max_len=180)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_null_byte(value)
        cleaned = sanitize_display_name(value, max_len=255)
        return cleaned or None


class DocumentUploadInitRequest(BaseModel):
    """Multi-file batch upload initialization payload (max 20 files/request)."""

    model_config = ConfigDict(extra="forbid")

    campaign_id: uuid.UUID | None = None
    folder_id: uuid.UUID | None = None
    files: list[DocumentUploadFileItem] = Field(min_length=1, max_length=20)
    ai_disclosure_level: AiDisclosureLevel | None = None
    ai_disclosure_tools: str | None = Field(default=None, max_length=200)
    ai_disclosure_note: str | None = Field(default=None, max_length=1000)

    @field_validator("ai_disclosure_tools", "ai_disclosure_note")
    @classmethod
    def _clean_disclosure_fields(cls, value: str | None) -> str | None:
        return _clean_optional_disclosure_text(value)

    @model_validator(mode="after")
    def _validate_disclosure(self) -> "DocumentUploadInitRequest":
        if self.ai_disclosure_level is None and (
            self.ai_disclosure_tools is not None or self.ai_disclosure_note is not None
        ):
            raise ValueError("Phải chọn mức độ khai báo AI trước khi nhập công cụ hoặc ghi chú.")
        if self.ai_disclosure_level == "none":
            self.ai_disclosure_tools = None
        return self


class DocumentUploadSlotOut(BaseModel):
    """Presigned PUT target for a newly staged document version."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    version_id: uuid.UUID
    version_no: int
    title: str
    original_filename: str
    upload_url: str
    method: Literal["PUT"] = "PUT"
    headers: dict[str, str]
    expires_at: datetime


class DocumentUploadInitResponse(BaseModel):
    """Batch response containing presigned PUT slots in input order."""

    model_config = ConfigDict(extra="forbid")

    items: list[DocumentUploadSlotOut]


class DocumentVersionInitRequest(BaseModel):
    """Request to upload a subsequent version (`v2+`) of an existing document."""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    content_type: AllowedMime
    size_bytes: int = Field(ge=16, le=_MAX_DOC_UPLOAD_BYTES)
    ai_disclosure_level: AiDisclosureLevel | None = None
    ai_disclosure_tools: str | None = Field(default=None, max_length=200)
    ai_disclosure_note: str | None = Field(default=None, max_length=1000)

    @field_validator("filename")
    @classmethod
    def _clean_filename(cls, value: str) -> str:
        _reject_null_byte(value)
        return sanitize_filename(value, max_len=180)

    @field_validator("ai_disclosure_tools", "ai_disclosure_note")
    @classmethod
    def _clean_disclosure_fields(cls, value: str | None) -> str | None:
        return _clean_optional_disclosure_text(value)

    @model_validator(mode="after")
    def _validate_disclosure(self) -> "DocumentVersionInitRequest":
        if self.ai_disclosure_level is None and (
            self.ai_disclosure_tools is not None or self.ai_disclosure_note is not None
        ):
            raise ValueError("Phải chọn mức độ khai báo AI trước khi nhập công cụ hoặc ghi chú.")
        if self.ai_disclosure_level == "none":
            self.ai_disclosure_tools = None
        return self


class DocumentVersionCompleteRequest(BaseModel):
    """Confirm browser finished uploading version bytes to RustFS presigned PUT URL."""

    model_config = ConfigDict(extra="forbid")

    version_id: uuid.UUID


class DocumentVersionOut(BaseModel):
    """Serialized document version DTO (strictly omits storage object_key)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    document_id: uuid.UUID
    version_no: int
    original_filename: str
    mime_type: str
    media_kind: MediaKindLiteral
    size_bytes: int
    sha256: str | None
    word_count: int | None
    image_phash: str | None
    image_dhash: str | None
    upload_status: VersionUploadStatusLiteral
    validation_error: str | None
    ai_disclosure_level: AiDisclosureLevel | None = None
    ai_disclosure_tools: str | None = None
    ai_disclosure_note: str | None = None
    ai_disclosed_at: datetime | None = None
    created_by: uuid.UUID
    created_at: datetime


class DocumentVersionListResponse(BaseModel):
    """Version history response ordered newest version first."""

    model_config = ConfigDict(extra="forbid")

    items: list[DocumentVersionOut]


class DocumentVersionDownloadOut(BaseModel):
    """Short-lived attachment presigned download URL response (<= 2 minutes)."""

    model_config = ConfigDict(extra="forbid")

    download_url: str
    expires_at: datetime


class DocumentOut(BaseModel):
    """Document DTO; `has_cross_author_duplicate` is populated ONLY for reviewers/admins."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    campaign_id: uuid.UUID | None
    folder_id: uuid.UUID | None
    owner_id: uuid.UUID
    owner_name: str | None
    title: str
    current_version_id: uuid.UUID | None
    current_version: DocumentVersionOut | None
    submission_status: SubmissionStatusLiteral
    is_final: bool
    is_late: bool
    has_cross_author_duplicate: bool | None = None
    tags: list[TagOut] = Field(default_factory=list)
    deleted_at: datetime | None = None
    purge_after: datetime | None = None
    created_at: datetime
    updated_at: datetime


class PaginatedDocuments(BaseModel):
    """Paginated documents search result."""

    model_config = ConfigDict(extra="forbid")

    items: list[DocumentOut]
    total: int
    limit: int
    offset: int


class DocumentUpdateRequest(BaseModel):
    """Rename, move folder, or replace assigned tags on a document."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=255)
    folder_id: uuid.UUID | None = None
    tag_ids: list[uuid.UUID] | None = Field(default=None, max_length=20)

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        _reject_null_byte(value)
        cleaned = sanitize_display_name(value, max_len=255)
        if not cleaned:
            raise ValueError("Title cannot be blank.")
        return cleaned


class ClipboardRequest(BaseModel):
    """Server-side copy/move batch request targeting a folder inside the same workspace."""

    model_config = ConfigDict(extra="forbid")

    action: ClipboardActionLiteral
    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    target_folder_id: uuid.UUID | None = None


class ClipboardItemSnapshot(BaseModel):
    """Per-document result enabling client Undo of move/copy."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    previous_folder_id: uuid.UUID | None
    new_folder_id: uuid.UUID | None


class ClipboardResultOut(BaseModel):
    """Clipboard copy/move outcome."""

    model_config = ConfigDict(extra="forbid")

    action: ClipboardActionLiteral
    affected_count: int
    items: list[DocumentOut]
    snapshots: list[ClipboardItemSnapshot] = Field(default_factory=list)


class TrashListResponse(BaseModel):
    """Trash listing response with workspace retention window."""

    model_config = ConfigDict(extra="forbid")

    items: list[DocumentOut]
    total: int
    limit: int
    offset: int
    retention_days: int
