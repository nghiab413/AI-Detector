"""Analysis result, detection signal, EXIF/XMP tree, revision advisor & compare schemas (v2)."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.file import AiDisclosureLevel, DisclosureAlignmentStatus

AnalysisStatus = Literal["queued", "running", "done", "failed"]
VerdictLevel = Literal["low", "medium", "high"]
SignalAxis = Literal["ai"]
SignalStatus = Literal["ok", "n/a", "error"]
AnalysisSortBy = Literal["created_at", "ai_probability"]
SortOrder = Literal["asc", "desc"]
FalsePositiveRiskLevel = Literal["low", "medium", "high"]
FalsePositiveFactorCode = Literal[
    "low_signal_confidence",
    "conflicting_signals",
    "partial_signal_coverage",
    "short_text_sample",
    "stripped_image_metadata",
    "formal_academic_style",
]


class CreateAnalysisRequest(BaseModel):
    """Request schema to enqueue an analysis for a ready file."""

    model_config = ConfigDict(extra="forbid")

    file_id: uuid.UUID
    output_language: Literal["vi", "en"] | None = None


class ExifTreeOut(BaseModel):
    """Structured 6-branch EXIF/XMP tree with role-based sensitive redaction flag."""

    model_config = ConfigDict(extra="forbid")

    camera: dict[str, str] = Field(default_factory=dict)
    lens: dict[str, str] = Field(default_factory=dict)
    timestamps: dict[str, str] = Field(default_factory=dict)
    software_and_ai: dict[str, str] = Field(default_factory=dict)
    color_and_image: dict[str, str] = Field(default_factory=dict)
    sensitive: dict[str, str] = Field(default_factory=dict)
    sensitive_redacted: bool = False
    has_exif: bool = False
    has_xmp: bool = False


class SignalOut(BaseModel):
    """Individual normalized detection signal."""

    model_config = ConfigDict(extra="forbid")

    signal_name: str
    display_name: str
    target_axis: SignalAxis
    value: float | None = Field(default=None, ge=0.0, le=1.0)
    weight: float = Field(ge=0.0, le=1.0)
    effective_weight: float = Field(ge=0.0, le=1.0)
    status: SignalStatus
    evidence: str
    details: dict[str, object] = Field(default_factory=dict)


class RemediationStepOut(BaseModel):
    """Actionable verification or remediation suggestion."""

    model_config = ConfigDict(extra="forbid")

    title: str
    description: str
    priority: Literal["low", "medium", "high"]


class SuspiciousSpanOut(BaseModel):
    """Highlighted document text span with rationale & excerpt."""

    model_config = ConfigDict(extra="forbid")

    start: int = Field(ge=0)
    end: int = Field(ge=0)
    quote: str | None = None
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    reason: str
    severity: Literal["low", "medium", "high"]


class DerivedArtifactOut(BaseModel):
    """Short-lived presigned visual overlay artifact (e.g., ELA heatmap)."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    label: str
    url: str
    expires_at: datetime


class AiDisclosureComparisonOut(BaseModel):
    """Author AI usage declaration paired with deterministic alignment vs detection."""

    model_config = ConfigDict(extra="forbid")

    level: AiDisclosureLevel | None = None
    tools: str | None = None
    note: str | None = None
    disclosed_at: datetime | None = None
    alignment_status: DisclosureAlignmentStatus = "not_disclosed"


class FalsePositiveFactorOut(BaseModel):
    """Single explainable factor that increases false-positive risk on an AI estimate."""

    model_config = ConfigDict(extra="forbid")

    code: FalsePositiveFactorCode
    severity: FalsePositiveRiskLevel
    metric: str | None = None


class FalsePositiveGuardOut(BaseModel):
    """Advisory false-positive risk assessment attached to completed analyses."""

    model_config = ConfigDict(extra="forbid")

    risk_level: FalsePositiveRiskLevel = "low"
    review_recommended: bool = False
    factors: list[FalsePositiveFactorOut] = Field(default_factory=list)


class AnalysisResult(BaseModel):
    """Standard analysis API response with mandatory disclaimer and limitations."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    file_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    document_version_id: uuid.UUID | None = None
    workspace_id: uuid.UUID | None = None
    campaign_id: uuid.UUID | None = None
    campaign_title: str | None = None
    ai_flag_threshold: float | None = None
    media_kind: Literal["image", "document"] | None = None
    original_filename: str | None = None
    run_no: int = Field(default=1, ge=1)
    status: AnalysisStatus
    progress: int = Field(ge=0, le=100)
    algorithm_version: str
    model_used: str | None = None
    ai_probability: float | None = Field(default=None, ge=0.0, le=100.0)
    confidence: float | None = Field(default=None, ge=0.0, le=100.0)
    verdict_level: VerdictLevel | None = None
    disclaimer: str
    signals: list[SignalOut] = Field(default_factory=list)
    explanation: str | None = None
    remediation: list[RemediationStepOut] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    suspicious_spans: list[SuspiciousSpanOut] = Field(default_factory=list)
    artifacts: list[DerivedArtifactOut] = Field(default_factory=list)
    ai_disclosure: AiDisclosureComparisonOut | None = None
    false_positive_guard: FalsePositiveGuardOut | None = None
    exif_tree: ExifTreeOut | None = None
    extracted_doc_meta: dict[str, object] = Field(default_factory=dict)
    error_code: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class AnalysisListItem(BaseModel):
    """Compact owner-scoped analysis item returned by `GET /api/v1/analyses`."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    file_id: uuid.UUID | None = None
    document_id: uuid.UUID | None = None
    document_version_id: uuid.UUID | None = None
    run_no: int = Field(default=1, ge=1)
    file_category: Literal["image", "pdf", "docx"]
    original_filename: str
    status: AnalysisStatus
    progress: int = Field(ge=0, le=100)
    algorithm_version: str
    ai_probability: float | None = Field(default=None, ge=0.0, le=100.0)
    confidence: float | None = Field(default=None, ge=0.0, le=100.0)
    verdict_level: VerdictLevel | None = None
    ai_disclosure_level: AiDisclosureLevel | None = None
    disclosure_alignment: DisclosureAlignmentStatus = "not_disclosed"
    error_code: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class PaginatedAnalyses(BaseModel):
    """Paginated list of analyses owned strictly by the authenticated user."""

    model_config = ConfigDict(extra="forbid")

    items: list[AnalysisListItem]
    total: int = Field(ge=0)
    limit: int = Field(ge=1, le=100)
    offset: int = Field(ge=0)


class VersionAnalysisHistoryOut(BaseModel):
    """All analysis runs (`run_no` desc) for a specific DocumentVersion."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    document_version_id: uuid.UUID
    items: list[AnalysisResult]
    total: int = Field(ge=0)


class RerunAnalysisRequest(BaseModel):
    """Optional request parameters for triggering an AI analysis re-run."""

    model_config = ConfigDict(extra="forbid")

    output_language: Literal["vi", "en"] | None = None


class RerunAnalysisOut(BaseModel):
    """202 Accepted response when enqueuing a fresh `run_no` analysis scan."""

    model_config = ConfigDict(extra="forbid")

    analysis_id: uuid.UUID
    job_id: uuid.UUID
    run_no: int = Field(ge=1)
    status: AnalysisStatus
    document_id: uuid.UUID
    document_version_id: uuid.UUID


class CampaignBatchRerunOut(BaseModel):
    """202 Accepted batch re-run summary across non-final campaign submissions."""

    model_config = ConfigDict(extra="forbid")

    campaign_id: uuid.UUID
    queued_count: int = Field(ge=0)
    skipped_count: int = Field(ge=0)
    job_ids: list[uuid.UUID] = Field(default_factory=list)


class RevisionSuggestionOut(BaseModel):
    """Single safe originality & transparency revision advisory entry."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    analysis_id: uuid.UUID
    span_index: int | None = None
    span_start: int | None = None
    span_end: int | None = None
    span_quote: str | None = None
    explanation: str
    suggestions: list[str]
    self_check_questions: list[str]
    is_fallback: bool
    created_at: datetime


class RevisionSuggestionListOut(BaseModel):
    """Revision advisory response bound to one analysis with ethical notice."""

    model_config = ConfigDict(extra="forbid")

    analysis_id: uuid.UUID
    disclaimer: str
    ethical_notice: str
    items: list[RevisionSuggestionOut]


class VersionCompareSummary(BaseModel):
    """Summary of one analyzed DocumentVersion in a v1↔v2 comparison."""

    model_config = ConfigDict(extra="forbid")

    version_id: uuid.UUID
    version_no: int = Field(ge=1)
    analysis_id: uuid.UUID
    run_no: int = Field(ge=1)
    ai_probability: float | None = Field(default=None, ge=0.0, le=100.0)
    confidence: float | None = Field(default=None, ge=0.0, le=100.0)
    verdict_level: VerdictLevel | None = None
    suspicious_spans_count: int = Field(ge=0)
    completed_at: datetime | None = None


class SignalDiffItem(BaseModel):
    """Per-signal comparison between two versions."""

    model_config = ConfigDict(extra="forbid")

    signal_name: str
    display_name: str
    status_v1: SignalStatus | None = None
    score_v1: float | None = None
    status_v2: SignalStatus | None = None
    score_v2: float | None = None
    delta: float | None = None


class DiffLineOut(BaseModel):
    """Single clean structured diff hunk line for plain text comparison."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["equal", "add", "remove"]
    text: str


class DocumentCompareOut(BaseModel):
    """Structured v1↔v2 AI + signal + text diff comparison response."""

    model_config = ConfigDict(extra="forbid")

    document_id: uuid.UUID
    document_title: str
    v1: VersionCompareSummary
    v2: VersionCompareSummary
    delta_ai: float
    similarity_v1: float | None = None
    similarity_v2: float | None = None
    delta_similarity: float | None = None
    suspicious_spans_v1: int = Field(ge=0)
    suspicious_spans_v2: int = Field(ge=0)
    delta_spans: int
    resolved_quotes: list[str] = Field(default_factory=list)
    new_quotes: list[str] = Field(default_factory=list)
    signals_diff: list[SignalDiffItem] = Field(default_factory=list)
    diff_lines: list[DiffLineOut] = Field(default_factory=list)
    disclaimer: str
