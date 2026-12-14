"""Pydantic v2 DTO schemas for Similarity Checks, Spans & Reference Library (Phase 10)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SimilarityStatusLiteral = Literal["queued", "running", "completed", "failed"]
MatchedSourceTypeLiteral = Literal["submission", "reference", "cross_workspace"]
MatchTypeLiteral = Literal["text_exact", "text_winnowing", "image_sha256", "image_perceptual"]
ReferenceStatusLiteral = Literal["pending", "indexed", "failed"]
ReferenceMediaKindLiteral = Literal["image", "document"]

_MAX_REFERENCE_UPLOAD_BYTES = 50 * 1024 * 1024


class MatchedSpanOut(BaseModel):
    """Exact aligned span between submitted document and candidate source."""

    model_config = ConfigDict(extra="forbid")

    source_start: int = Field(ge=0)
    source_end: int = Field(ge=0)
    target_start: int | None = Field(default=None, ge=0)
    target_end: int | None = Field(default=None, ge=0)
    snippet: str = ""
    target_snippet: str | None = None
    word_count: int = Field(default=0, ge=0)


class SimilarityMatchOut(BaseModel):
    """Role-filtered & privacy-masked matched source item."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    matched_source_type: MatchedSourceTypeLiteral
    matched_source_id: uuid.UUID | None = None
    matched_document_id: uuid.UUID | None = None
    is_masked: bool = False
    match_type: MatchTypeLiteral
    similarity_percent: float = Field(ge=0.0, le=100.0)
    hamming_distance: int | None = Field(default=None, ge=0)
    matched_word_count: int = Field(default=0, ge=0)
    display_label: str
    shared_tags: list[str] = Field(default_factory=list)
    metadata_overlap: list[str] = Field(default_factory=list)
    same_campaign: bool = False
    matched_spans: list[MatchedSpanOut] = Field(default_factory=list)
    accepted_citation: bool = False
    citation_note: str | None = None
    reviewed_at: datetime | None = None


class SimilarityRunSummaryOut(BaseModel):
    """Lightweight run switcher item for version similarity history."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    run_no: int = Field(ge=1)
    status: SimilarityStatusLiteral
    similarity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    effective_similarity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    created_at: datetime
    completed_at: datetime | None = None


class SimilarityResultOut(BaseModel):
    """Isolated similarity report response for a DocumentVersion (never mixes AI score)."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    document_id: uuid.UUID
    document_version_id: uuid.UUID
    workspace_id: uuid.UUID
    run_no: int = Field(ge=1)
    status: SimilarityStatusLiteral
    similarity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    effective_similarity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    matched_word_count: int = Field(default=0, ge=0)
    total_word_count: int = Field(default=0, ge=0)
    campaign_similarity_flag_threshold: int | None = Field(default=None, ge=0, le=100)
    flagged_by_similarity: bool = False
    cross_workspace_included: bool = False
    exclude_quotes: bool = False
    exclude_references: bool = False
    author_visibility_restricted: bool = False
    self_version_count: int = Field(default=0, ge=0)
    algorithm_version: str = "1.0"
    disclaimer: str
    limitations: list[str] = Field(default_factory=list)
    document_text_preview: str | None = None
    runs: list[SimilarityRunSummaryOut] = Field(default_factory=list)
    matches: list[SimilarityMatchOut] = Field(default_factory=list)
    error_code: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


class SimilarityRerunOut(BaseModel):
    """Response when queuing/reusing a similarity rerun job."""

    model_config = ConfigDict(extra="forbid")

    similarity_id: uuid.UUID
    job_id: uuid.UUID | None = None
    document_id: uuid.UUID
    document_version_id: uuid.UUID
    run_no: int = Field(ge=1)
    status: SimilarityStatusLiteral
    deduped: bool = False


class CitationDecisionRequest(BaseModel):
    """Reviewer toggle marking a matched source as accepted valid citation."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    accepted_citation: bool
    citation_note: str | None = Field(default=None, max_length=300)

    @field_validator("citation_note")
    @classmethod
    def _clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if "\x00" in value:
            raise ValueError("Null bytes are forbidden.")
        cleaned = value.strip()
        return cleaned or None


class CitationDecisionOut(BaseModel):
    """Updated match + recomputed effective similarity score after reviewer toggle."""

    model_config = ConfigDict(extra="forbid")

    match_id: uuid.UUID
    similarity_result_id: uuid.UUID
    accepted_citation: bool
    citation_note: str | None = None
    effective_similarity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    reviewed_at: datetime | None = None


class SimilaritySourcePreviewOut(BaseModel):
    """Full matched source text/spans returned exclusively to authorized Reviewers."""

    model_config = ConfigDict(extra="forbid")

    match_id: uuid.UUID
    matched_source_type: Literal["submission", "reference"]
    title: str
    source_label: str | None = None
    source_text: str
    target_text: str
    matched_spans: list[MatchedSpanOut] = Field(default_factory=list)


class ReferenceUploadInitRequest(BaseModel):
    """Request to initialize a Reference Library upload via presigned PUT."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=2, max_length=255)
    source_label: str | None = Field(default=None, max_length=255)
    is_template_exclusion: bool = False
    original_filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=3, max_length=128)
    size_bytes: int = Field(gt=0, le=_MAX_REFERENCE_UPLOAD_BYTES)

    @field_validator("title", "source_label", "original_filename")
    @classmethod
    def _reject_null_bytes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if "\x00" in value:
            raise ValueError("Null bytes are forbidden.")
        cleaned = value.strip()
        return cleaned or None


class ReferenceUploadInitOut(BaseModel):
    """Presigned RustFS upload URL and newly staged reference record."""

    model_config = ConfigDict(extra="forbid")

    reference_id: uuid.UUID
    workspace_id: uuid.UUID
    upload_url: str
    headers: dict[str, str] = Field(default_factory=dict)
    expires_in: int = Field(ge=30, le=300)
    status: ReferenceStatusLiteral = "pending"


class ReferenceUploadCompleteRequest(BaseModel):
    """Confirm completion of presigned PUT to trigger indexing worker."""

    model_config = ConfigDict(extra="forbid")

    expected_sha256: str | None = Field(default=None, min_length=64, max_length=64)


class ReferenceDocumentOut(BaseModel):
    """Workspace reference corpus item DTO."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    workspace_id: uuid.UUID
    title: str
    source_label: str | None = None
    is_template_exclusion: bool = False
    original_filename: str
    mime_type: str
    media_kind: ReferenceMediaKindLiteral
    size_bytes: int
    sha256: str | None = None
    word_count: int | None = None
    status: ReferenceStatusLiteral
    error_code: str | None = None
    uploaded_by: uuid.UUID
    created_at: datetime


class PaginatedReferencesOut(BaseModel):
    """Paginated list of workspace reference documents."""

    model_config = ConfigDict(extra="forbid")

    items: list[ReferenceDocumentOut]
    total: int
    limit: int
    offset: int
