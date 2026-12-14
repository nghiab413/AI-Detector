"""ORM models for Reference Library, Text Fingerprints & Similarity Results (Phase 10)."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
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


class ReferenceDocument(Base):
    """Reviewer-managed reference corpus item inside a workspace (Phase 10)."""

    __tablename__ = "reference_documents"
    __table_args__ = (
        CheckConstraint("media_kind IN ('image', 'document')", name="media_kind_valid"),
        CheckConstraint("status IN ('pending', 'indexed', 'failed')", name="status_valid"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        Index(
            "idx_ref_docs_ws_active",
            "workspace_id",
            desc("created_at"),
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("idx_ref_docs_ws_sha256", "workspace_id", "sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    source_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_template_exclusion: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    object_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    extracted_text_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    media_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    word_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_phash: Mapped[str | None] = mapped_column(String(16), nullable=True)
    image_dhash: Mapped[str | None] = mapped_column(String(16), nullable=True)
    embedded_image_hashes_json: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    metadata_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    uploaded_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentFingerprint(Base):
    """Inverted winnowing text fingerprint row for fast candidate retrieval."""

    __tablename__ = "document_fingerprints"
    __table_args__ = (
        CheckConstraint("source_type IN ('submission', 'reference')", name="source_type_valid"),
        Index("idx_fp_workspace_hash", "workspace_id", "hash_value"),
        Index("idx_fp_hash", "hash_value"),
        Index("idx_fp_source", "source_type", "source_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    source_type: Mapped[str] = mapped_column(String(16), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    hash_value: Mapped[int] = mapped_column(BigInteger, nullable=False)
    token_offset: Mapped[int] = mapped_column(Integer, nullable=False)
    char_start: Mapped[int] = mapped_column(Integer, nullable=False)
    char_end: Mapped[int] = mapped_column(Integer, nullable=False)


class SimilarityResult(Base):
    """Similarity check run result isolated from AI probability (Phase 10)."""

    __tablename__ = "similarity_results"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="status_valid",
        ),
        CheckConstraint(
            "similarity_score IS NULL OR (similarity_score >= 0 AND similarity_score <= 100)",
            name="score_range",
        ),
        CheckConstraint(
            "effective_similarity_score IS NULL OR "
            "(effective_similarity_score >= 0 AND effective_similarity_score <= 100)",
            name="effective_score_range",
        ),
        CheckConstraint("run_no >= 1", name="run_no_positive"),
        UniqueConstraint("document_version_id", "run_no", name="uq_sim_results_version_run_no"),
        Index(
            "uq_sim_results_version_active",
            "document_version_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
        Index("idx_sim_results_ws_version", "workspace_id", "document_version_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    document_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False
    )
    run_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="queued")
    similarity_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    effective_similarity_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    matched_word_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    total_word_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    cross_workspace_included: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    exclude_quotes: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    exclude_references: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    corpus_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    algorithm_version: Mapped[str] = mapped_column(String(16), nullable=False, server_default="1.0")
    limitations_json: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SimilarityMatch(Base):
    """Per-source similarity overlap detail and reviewer valid-citation decision."""

    __tablename__ = "similarity_matches"
    __table_args__ = (
        CheckConstraint(
            "matched_source_type IN ('submission', 'reference', 'cross_workspace')",
            name="source_type_valid",
        ),
        CheckConstraint(
            "match_type IN ('text_exact', 'text_winnowing', 'image_sha256', 'image_perceptual')",
            name="match_type_valid",
        ),
        CheckConstraint(
            "similarity_percent >= 0 AND similarity_percent <= 100",
            name="percent_range",
        ),
        Index("idx_sim_matches_result", "similarity_result_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    similarity_result_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("similarity_results.id", ondelete="CASCADE"), nullable=False
    )
    matched_source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    matched_source_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    matched_document_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    matched_workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    is_masked: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    match_type: Mapped[str] = mapped_column(String(24), nullable=False)
    similarity_percent: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    hamming_distance: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    matched_word_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    matched_spans_json: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    metadata_summary_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    accepted_citation: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    citation_note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
