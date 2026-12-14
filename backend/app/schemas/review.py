"""Pydantic v2 schemas for Phase 11 Review Queue, Annotations, Templates & Appeals."""

import math
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.document import MediaKindLiteral, SubmissionStatusLiteral
from app.schemas.file import AllowedMime

ReviewDecisionLiteral = Literal["approved", "rejected"]
NoteVisibilityLiteral = Literal["internal", "author_visible"]
NoteAnchorTypeLiteral = Literal["general", "text_offset", "image_bbox"]
NoteRevisionActionLiteral = Literal["edited", "deleted"]
AppealStatusLiteral = Literal["open", "upheld", "overturned"]
AppealResolutionLiteral = Literal["upheld", "overturned"]
AttachmentUploadStatusLiteral = Literal["pending", "validated", "failed"]
AdminOverrideStatusLiteral = Literal["approved", "rejected", "pending_review"]
ReviewQueueSortLiteral = Literal[
    "priority",
    "ai_desc",
    "similarity_desc",
    "created_desc",
    "created_asc",
]
BulkReviewActionLiteral = Literal["assign", "approve_unflagged"]

MAX_TEXT_ANCHOR_SPAN = 20_000
MAX_APPEAL_ATTACHMENT_BYTES = 20 * 1024 * 1024
_BBOX_EPSILON = 1e-4


def _clean_plain_text(value: str, *, field_name: str, min_len: int = 1) -> str:
    """Strip null bytes and outer whitespace while preserving plain user text safely."""
    cleaned = value.replace("\x00", "").strip()
    if len(cleaned) < min_len:
        raise ValueError(f"{field_name} phải có tối thiểu {min_len} ký tự.")
    return cleaned


class TextOffsetAnchor(BaseModel):
    """Character-range anchor referencing extracted document text `[start, end)`."""

    model_config = ConfigDict(extra="forbid")

    start: int = Field(ge=0, le=5_000_000)
    end: int = Field(ge=1, le=5_000_000)
    quote: str | None = Field(default=None, max_length=400)

    @model_validator(mode="after")
    def validate_range(self) -> "TextOffsetAnchor":
        """Ensure non-empty bounded character span."""
        if self.end <= self.start:
            raise ValueError("Chỉ số kết thúc phải lớn hơn chỉ số bắt đầu.")
        if self.end - self.start > MAX_TEXT_ANCHOR_SPAN:
            raise ValueError("Đoạn văn bản neo ghi chú vượt quá giới hạn cho phép.")
        return self


class ImageBboxAnchor(BaseModel):
    """Normalized `[0, 1]` bounding box anchor for image annotations."""

    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0.0, lt=1.0)
    y: float = Field(ge=0.0, lt=1.0)
    w: float = Field(ge=0.01, le=1.0)
    h: float = Field(ge=0.01, le=1.0)

    @model_validator(mode="after")
    def validate_bounds(self) -> "ImageBboxAnchor":
        """Reject NaN/Inf or boxes extending past image bounds."""
        coords = (self.x, self.y, self.w, self.h)
        if not all(math.isfinite(val) for val in coords):
            raise ValueError("Tọa độ vùng ảnh không hợp lệ.")
        if self.x + self.w > 1.0 + _BBOX_EPSILON or self.y + self.h > 1.0 + _BBOX_EPSILON:
            raise ValueError("Vùng đánh dấu vượt quá kích thước chuẩn hóa [0..1] của ảnh.")
        return self


class ReviewLockOut(BaseModel):
    """Temporary review lock metadata on a submission."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    locked_by: uuid.UUID | None = None
    locked_by_name: str | None = None
    locked_until: datetime | None = None
    is_locked_by_me: bool = False
    is_active: bool = False


class ReviewDecisionRequest(BaseModel):
    """Reviewer decision request on a submission."""

    model_config = ConfigDict(extra="forbid")

    decision: ReviewDecisionLiteral
    reason: str | None = Field(default=None, max_length=4000)
    force_takeover: bool = False

    @field_validator("reason")
    @classmethod
    def sanitize_reason(cls, value: str | None) -> str | None:
        """Strip null bytes and trim optional reason text."""
        if value is None:
            return None
        cleaned = value.replace("\x00", "").strip()
        return cleaned or None


class ReviewAssigneeRequest(BaseModel):
    """Assign or unassign a workspace reviewer to a document."""

    model_config = ConfigDict(extra="forbid")

    assigned_reviewer_id: uuid.UUID | None = None


class BulkReviewRequest(BaseModel):
    """Safe bulk queue action (assign reviewer or approve unflagged pending submissions)."""

    model_config = ConfigDict(extra="forbid")

    action: BulkReviewActionLiteral
    document_ids: list[uuid.UUID] = Field(min_length=1, max_length=50)
    assigned_reviewer_id: uuid.UUID | None = None
    reason: str | None = Field(default=None, max_length=1000)

    @field_validator("document_ids")
    @classmethod
    def deduplicate_ids(cls, value: list[uuid.UUID]) -> list[uuid.UUID]:
        """Deduplicate preserving order."""
        return list(dict.fromkeys(value))


class BulkReviewSkippedItem(BaseModel):
    """Per-document skip entry reported from a safe bulk queue operation."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    reason_code: str


class BulkReviewResponse(BaseModel):
    """Outcome summary of a bulk review queue action."""

    model_config = ConfigDict(extra="forbid")

    action: BulkReviewActionLiteral
    succeeded_ids: list[uuid.UUID]
    skipped: list[BulkReviewSkippedItem]


class ReviewOut(BaseModel):
    """Immutable review decision history item."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: uuid.UUID | None = None
    workspace_id: uuid.UUID
    reviewer_id: uuid.UUID
    reviewer_name: str | None = None
    decision: ReviewDecisionLiteral
    previous_status: SubmissionStatusLiteral
    resulting_status: SubmissionStatusLiteral
    reason: str | None = None
    is_admin_override: bool = False
    created_at: datetime


class ReviewQueueCountsOut(BaseModel):
    """Status counters for the workspace review queue."""

    model_config = ConfigDict(extra="forbid")

    flagged: int = 0
    appealed: int = 0
    pending_review: int = 0
    approved: int = 0
    rejected: int = 0
    total: int = 0


class ReviewQueueItemOut(BaseModel):
    """Row item in the S11 Review Queue table (2 separate AI & Similarity axes)."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    workspace_id: uuid.UUID
    campaign_id: uuid.UUID | None = None
    campaign_title: str | None = None
    title: str
    owner_id: uuid.UUID | None = None
    owner_name: str | None = None
    blind_grading_active: bool = False
    current_version_id: uuid.UUID | None = None
    media_kind: MediaKindLiteral | None = None
    submission_status: SubmissionStatusLiteral
    is_final: bool
    is_late: bool
    has_cross_author_duplicate: bool
    ai_probability: float | None = None
    similarity_score: float | None = None
    assigned_reviewer_id: uuid.UUID | None = None
    assigned_reviewer_name: str | None = None
    review_lock: ReviewLockOut
    open_appeal_id: uuid.UUID | None = None
    notes_count: int = 0
    created_at: datetime
    updated_at: datetime


class ReviewQueueResponse(BaseModel):
    """Paginated Review Queue response with status counts."""

    model_config = ConfigDict(extra="forbid")

    items: list[ReviewQueueItemOut]
    counts: ReviewQueueCountsOut
    total: int
    limit: int
    offset: int


class ReviewQueueFilters(BaseModel):
    """Typed filter criteria for listing the workspace review queue."""

    model_config = ConfigDict(extra="forbid")

    status: SubmissionStatusLiteral | None = None
    campaign_id: uuid.UUID | None = None
    assigned_to: uuid.UUID | None = None
    unassigned_only: bool = False
    min_ai: float | None = Field(default=None, ge=0.0, le=100.0)
    min_similarity: float | None = Field(default=None, ge=0.0, le=100.0)
    is_late: bool | None = None
    search: str | None = Field(default=None, max_length=120)
    sort: ReviewQueueSortLiteral = "priority"
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class ReviewNoteCreateRequest(BaseModel):
    """Create a general or positioned annotation note on a submission."""

    model_config = ConfigDict(extra="forbid")

    document_version_id: uuid.UUID | None = None
    visibility: NoteVisibilityLiteral = "author_visible"
    anchor_type: NoteAnchorTypeLiteral = "general"
    text_anchor: TextOffsetAnchor | None = None
    image_anchor: ImageBboxAnchor | None = None
    body: str = Field(min_length=1, max_length=4000)

    @field_validator("body")
    @classmethod
    def sanitize_body(cls, value: str) -> str:
        """Strip null bytes and enforce non-empty plain text body."""
        return _clean_plain_text(value, field_name="Nội dung ghi chú", min_len=1)

    @model_validator(mode="after")
    def validate_anchor_consistency(self) -> "ReviewNoteCreateRequest":
        """Require matching anchor payload strictly matching `anchor_type`."""
        if self.anchor_type == "general":
            if self.text_anchor is not None or self.image_anchor is not None:
                raise ValueError("Ghi chú chung không đi kèm tọa độ neo.")
        elif self.anchor_type == "text_offset":
            if self.text_anchor is None or self.image_anchor is not None:
                raise ValueError("Ghi chú văn bản bắt buộc cung cấp `text_anchor`.")
        elif self.anchor_type == "image_bbox":
            if self.image_anchor is None or self.text_anchor is not None:
                raise ValueError("Ghi chú ảnh bắt buộc cung cấp `image_anchor`.")
        return self


class ReviewNoteUpdateRequest(BaseModel):
    """Update an existing note body (records revision history)."""

    model_config = ConfigDict(extra="forbid")

    body: str = Field(min_length=1, max_length=4000)

    @field_validator("body")
    @classmethod
    def sanitize_body(cls, value: str) -> str:
        """Strip null bytes and enforce non-empty plain text body."""
        return _clean_plain_text(value, field_name="Nội dung ghi chú", min_len=1)


class ReviewNoteRevisionOut(BaseModel):
    """Historical edit/delete snapshot for a review note."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    note_id: uuid.UUID
    actor_id: uuid.UUID
    actor_name: str | None = None
    action: NoteRevisionActionLiteral
    previous_body: str
    new_body: str | None = None
    created_at: datetime


class ReviewNoteOut(BaseModel):
    """Annotation note response DTO."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: uuid.UUID | None = None
    workspace_id: uuid.UUID
    author_id: uuid.UUID
    author_name: str | None = None
    author_role: str | None = None
    visibility: NoteVisibilityLiteral
    anchor_type: NoteAnchorTypeLiteral
    anchor_json: dict[str, object] | None = None
    body: str
    is_edited: bool
    edited_at: datetime | None = None
    deleted_at: datetime | None = None
    created_at: datetime
    revisions: list[ReviewNoteRevisionOut] = Field(default_factory=list)


class ReviewNoteListResponse(BaseModel):
    """List of notes visible to caller on a document."""

    model_config = ConfigDict(extra="forbid")

    items: list[ReviewNoteOut]
    total: int


class ReviewNoteTemplateCreateRequest(BaseModel):
    """Create a workspace canned review template."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=2, max_length=120)
    body: str = Field(min_length=5, max_length=4000)
    default_visibility: NoteVisibilityLiteral = "author_visible"

    @field_validator("title")
    @classmethod
    def sanitize_title(cls, value: str) -> str:
        """Trim and validate title."""
        return _clean_plain_text(value, field_name="Tiêu đề mẫu", min_len=2)

    @field_validator("body")
    @classmethod
    def sanitize_body(cls, value: str) -> str:
        """Trim and validate template body."""
        return _clean_plain_text(value, field_name="Nội dung mẫu", min_len=5)


class ReviewNoteTemplateOut(BaseModel):
    """Workspace canned review template DTO."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    title: str
    body: str
    default_visibility: NoteVisibilityLiteral
    is_builtin: bool = False
    created_by: uuid.UUID | None = None
    created_at: datetime | None = None


class ReviewNoteTemplateListResponse(BaseModel):
    """List of workspace canned templates."""

    model_config = ConfigDict(extra="forbid")

    items: list[ReviewNoteTemplateOut]


class AppealCreateRequest(BaseModel):
    """Author appeal submission against a rejected review."""

    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=20, max_length=4000)

    @field_validator("reason")
    @classmethod
    def sanitize_reason(cls, value: str) -> str:
        """Require at least 20 non-whitespace characters."""
        return _clean_plain_text(value, field_name="Lý do khiếu nại", min_len=20)


class AppealResolveRequest(BaseModel):
    """Reviewer resolution of an open appeal (locks submission `is_final = true`)."""

    model_config = ConfigDict(extra="forbid")

    decision: AppealResolutionLiteral
    resolution_note: str = Field(min_length=10, max_length=4000)

    @field_validator("resolution_note")
    @classmethod
    def sanitize_note(cls, value: str) -> str:
        """Require at least 10 non-whitespace characters for resolution justification."""
        return _clean_plain_text(value, field_name="Ghi chú kết luận", min_len=10)


class AppealAttachmentPresignRequest(BaseModel):
    """Request presigned PUT slot for an appeal evidence file."""

    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    content_type: AllowedMime
    size_bytes: int = Field(ge=16, le=MAX_APPEAL_ATTACHMENT_BYTES)


class AppealAttachmentOut(BaseModel):
    """Evidence attachment metadata (never exposes internal S3 object_key)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    appeal_id: uuid.UUID
    original_filename: str
    mime_type: str
    size_bytes: int
    sha256: str | None = None
    upload_status: AttachmentUploadStatusLiteral
    validation_error: str | None = None
    created_at: datetime


class AppealAttachmentPresignResponse(BaseModel):
    """Presigned PUT response for uploading appeal evidence directly to RustFS."""

    model_config = ConfigDict(extra="forbid")

    attachment: AppealAttachmentOut
    upload_url: str
    method: Literal["PUT"] = "PUT"
    headers: dict[str, str]
    expires_at: datetime


class AppealAttachmentDownloadResponse(BaseModel):
    """Short-lived presigned GET download URL for a validated appeal attachment."""

    model_config = ConfigDict(extra="forbid")

    attachment_id: uuid.UUID
    download_url: str
    expires_at: datetime


class AppealOut(BaseModel):
    """Appeal record with nested evidence attachments."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    document_id: uuid.UUID
    workspace_id: uuid.UUID
    review_id: uuid.UUID
    author_id: uuid.UUID
    author_name: str | None = None
    reason: str
    status: AppealStatusLiteral
    resolved_by: uuid.UUID | None = None
    resolved_by_name: str | None = None
    resolution_note: str | None = None
    resolved_at: datetime | None = None
    created_at: datetime
    attachments: list[AppealAttachmentOut] = Field(default_factory=list)


class AdminSubmissionOverrideRequest(BaseModel):
    """System-admin emergency override for a finalized or locked submission."""

    model_config = ConfigDict(extra="forbid")

    target_status: AdminOverrideStatusLiteral
    is_final: bool = False
    reason: str = Field(min_length=20, max_length=4000)

    @field_validator("reason")
    @classmethod
    def sanitize_reason(cls, value: str) -> str:
        """Require mandatory audit justification >= 20 chars."""
        return _clean_plain_text(value, field_name="Lý do ghi đè quản trị", min_len=20)


class DocumentReviewSummaryOut(BaseModel):
    """Aggregated review/appeal state, history, lock, and eligibility for a document."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    workspace_id: uuid.UUID
    campaign_id: uuid.UUID | None = None
    title: str
    submission_status: SubmissionStatusLiteral
    is_final: bool
    is_late: bool
    assigned_reviewer_id: uuid.UUID | None = None
    assigned_reviewer_name: str | None = None
    review_lock: ReviewLockOut | None = None
    can_appeal: bool = False
    appeal_disabled_reason: str | None = None
    appeal_deadline: datetime | None = None
    appeal_window_days: int = 7
    reviews: list[ReviewOut] = Field(default_factory=list)
    appeals: list[AppealOut] = Field(default_factory=list)
