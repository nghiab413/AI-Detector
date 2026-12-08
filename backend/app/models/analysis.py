"""Analysis, AnalysisSignal & RevisionSuggestion ORM models (Phase 9 AI-only v2)."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    desc,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Analysis(Base):
    """Asynchronous AI detection/forensics analysis job & result (File v1 + Version v2)."""

    __tablename__ = "analyses"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="status_valid"),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress_range"),
        CheckConstraint("run_no >= 1", name="run_no_positive"),
        CheckConstraint(
            "file_id IS NOT NULL OR document_version_id IS NOT NULL",
            name="target_present",
        ),
        CheckConstraint(
            "ai_probability IS NULL OR (ai_probability >= 0 AND ai_probability <= 100)",
            name="ai_probability_range",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 100)",
            name="confidence_range",
        ),
        CheckConstraint(
            "verdict_level IS NULL OR verdict_level IN ('low', 'medium', 'high')",
            name="verdict_level_valid",
        ),
        Index(
            "uq_analyses_file_algo",
            "file_id",
            "algorithm_version",
            unique=True,
            postgresql_where=text(
                "file_id IS NOT NULL AND status IN ('queued', 'running', 'done')"
            ),
        ),
        Index(
            "uq_analyses_version_run_no",
            "document_version_id",
            "run_no",
            unique=True,
            postgresql_where=text("document_version_id IS NOT NULL"),
        ),
        Index(
            "uq_analyses_version_active",
            "document_version_id",
            unique=True,
            postgresql_where=text(
                "document_version_id IS NOT NULL AND status IN ('queued', 'running')"
            ),
        ),
        Index("idx_analyses_owner_created", "owner_id", desc("created_at")),
        Index("idx_analyses_owner_status", "owner_id", "status"),
        Index(
            "idx_analyses_ws_version",
            "workspace_id",
            "document_version_id",
            postgresql_where=text("document_version_id IS NOT NULL"),
        ),
        Index(
            "idx_analyses_cache_lookup",
            "owner_id",
            "content_sha256",
            "algorithm_version",
            postgresql_where=text("status = 'done'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True
    )
    file_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("files.id", ondelete="CASCADE"), nullable=True
    )
    document_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=True
    )
    run_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    algorithm_version: Mapped[str] = mapped_column(String(32), nullable=False)
    model_used: Mapped[str | None] = mapped_column(String(64), nullable=True)
    content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="queued")
    progress: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    ai_probability: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    verdict_level: Mapped[str | None] = mapped_column(String(16), nullable=True)
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
    remediation: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    limitations: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    suspicious_spans: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    derived_artifacts: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    exif_tree_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    ela_artifact_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    extracted_doc_meta_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AnalysisSignal(Base):
    """Individual forensics/text detection signal contributing to an analysis."""

    __tablename__ = "analysis_signals"
    __table_args__ = (
        CheckConstraint("target_axis = 'ai'", name="target_axis_valid"),
        CheckConstraint("value IS NULL OR (value >= 0 AND value <= 1)", name="value_range"),
        CheckConstraint("weight >= 0 AND weight <= 1", name="weight_range"),
        CheckConstraint(
            "effective_weight >= 0 AND effective_weight <= 1", name="effective_weight_range"
        ),
        CheckConstraint("status IN ('ok', 'n/a', 'error')", name="status_valid"),
        CheckConstraint("duration_ms IS NULL OR duration_ms >= 0", name="duration_non_negative"),
        UniqueConstraint("analysis_id", "signal_name", name="uq_analysis_signals_analysis_signal"),
        Index("idx_analysis_signals_owner_analysis", "owner_id", "analysis_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    analysis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False
    )
    signal_name: Mapped[str] = mapped_column(String(64), nullable=False)
    target_axis: Mapped[str] = mapped_column(String(16), nullable=False)
    value: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    weight: Mapped[Decimal] = mapped_column(Numeric(5, 4), nullable=False)
    effective_weight: Mapped[Decimal] = mapped_column(
        Numeric(5, 4), nullable=False, server_default="0"
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    evidence: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class RevisionSuggestion(Base):
    """Safe ethical originality & transparency advisory items for an analysis (v2)."""

    __tablename__ = "revision_suggestions"
    __table_args__ = (
        Index("idx_rev_sugg_analysis_idx", "analysis_id", "span_index"),
        Index("idx_rev_sugg_owner_analysis", "owner_id", "analysis_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    analysis_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("analyses.id", ondelete="CASCADE"), nullable=False
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True
    )
    span_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    span_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    span_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    span_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    suggestions_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    self_check_questions_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    is_fallback: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
