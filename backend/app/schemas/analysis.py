"""Analysis result and detection signal Pydantic v2 schemas."""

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
    """Highlighted document text span with rationale."""

    model_config = ConfigDict(extra="forbid")

    start: int = Field(ge=0)
    end: int = Field(ge=0)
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
    file_id: uuid.UUID
    status: AnalysisStatus
    progress: int = Field(ge=0, le=100)
    algorithm_version: str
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
    error_code: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


class AnalysisListItem(BaseModel):
    """Compact owner-scoped analysis item returned by `GET /api/v1/analyses`."""

    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID
    file_id: uuid.UUID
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
