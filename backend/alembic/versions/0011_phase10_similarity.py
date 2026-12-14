"""Alembic migration 0011: Phase 10 Similarity Engine, Fingerprints & Reference Library.

Revision ID: 0011_phase10_similarity
Revises: 0010_phase9_ai_core_v2
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0011_phase10_similarity"
down_revision: str | None = "0010_phase9_ai_core_v2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create Phase 10 similarity tables and extend campaigns/document_versions."""
    op.add_column(
        "campaigns",
        sa.Column(
            "similarity_exclude_quotes",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "similarity_exclude_references",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.add_column(
        "campaigns",
        sa.Column(
            "similarity_author_visible",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
    )

    op.add_column(
        "document_versions",
        sa.Column(
            "extracted_meta_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "document_versions",
        sa.Column(
            "embedded_image_hashes_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )

    op.create_table(
        "reference_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("source_label", sa.String(length=255), nullable=True),
        sa.Column("object_key", sa.Text(), nullable=False, unique=True),
        sa.Column("extracted_text_key", sa.Text(), nullable=True),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("media_kind", sa.String(length=16), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("word_count", sa.Integer(), nullable=True),
        sa.Column("image_phash", sa.String(length=16), nullable=True),
        sa.Column("image_dhash", sa.String(length=16), nullable=True),
        sa.Column(
            "embedded_image_hashes_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column(
            "uploaded_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "media_kind IN ('image', 'document')",
            name="ck_reference_documents_media_kind_valid",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'indexed', 'failed')",
            name="ck_reference_documents_status_valid",
        ),
        sa.CheckConstraint("size_bytes > 0", name="ck_reference_documents_size_positive"),
    )
    op.create_index(
        "idx_ref_docs_ws_active",
        "reference_documents",
        ["workspace_id", sa.desc("created_at")],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("idx_ref_docs_ws_sha256", "reference_documents", ["workspace_id", "sha256"])
    op.execute(
        "CREATE INDEX idx_ref_docs_title_trgm ON reference_documents USING gin (title gin_trgm_ops)"
    )

    op.create_table(
        "document_fingerprints",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True, nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("source_type", sa.String(length=16), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("hash_value", sa.BigInteger(), nullable=False),
        sa.Column("token_offset", sa.Integer(), nullable=False),
        sa.Column("char_start", sa.Integer(), nullable=False),
        sa.Column("char_end", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "source_type IN ('submission', 'reference')",
            name="ck_document_fingerprints_source_type_valid",
        ),
    )
    op.create_index(
        "idx_fp_workspace_hash", "document_fingerprints", ["workspace_id", "hash_value"]
    )
    op.create_index("idx_fp_hash", "document_fingerprints", ["hash_value"])
    op.create_index("idx_fp_source", "document_fingerprints", ["source_type", "source_id"])

    op.create_table(
        "similarity_results",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("run_no", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="queued"),
        sa.Column("similarity_score", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("effective_similarity_score", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("matched_word_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_word_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "cross_workspace_included",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column("exclude_quotes", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("exclude_references", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("corpus_version", sa.String(length=64), nullable=True),
        sa.Column("algorithm_version", sa.String(length=16), nullable=False, server_default="1.0"),
        sa.Column(
            "limitations_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="ck_similarity_results_status_valid",
        ),
        sa.CheckConstraint(
            "similarity_score IS NULL OR (similarity_score >= 0 AND similarity_score <= 100)",
            name="ck_similarity_results_score_range",
        ),
        sa.CheckConstraint(
            "effective_similarity_score IS NULL OR "
            "(effective_similarity_score >= 0 AND effective_similarity_score <= 100)",
            name="ck_similarity_results_effective_score_range",
        ),
        sa.CheckConstraint("run_no >= 1", name="ck_similarity_results_run_no_positive"),
        sa.UniqueConstraint("document_version_id", "run_no", name="uq_sim_results_version_run_no"),
    )
    op.create_index(
        "uq_sim_results_version_active",
        "similarity_results",
        ["document_version_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )
    op.create_index(
        "idx_sim_results_ws_version",
        "similarity_results",
        ["workspace_id", "document_version_id"],
    )

    op.create_table(
        "similarity_matches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "similarity_result_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("similarity_results.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("matched_source_type", sa.String(length=24), nullable=False),
        sa.Column("matched_source_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("matched_document_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("matched_workspace_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("is_masked", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("match_type", sa.String(length=24), nullable=False),
        sa.Column("similarity_percent", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("hamming_distance", sa.SmallInteger(), nullable=True),
        sa.Column("matched_word_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "matched_spans_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "metadata_summary_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("accepted_citation", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("citation_note", sa.String(length=300), nullable=True),
        sa.Column(
            "reviewed_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "matched_source_type IN ('submission', 'reference', 'cross_workspace')",
            name="ck_similarity_matches_source_type_valid",
        ),
        sa.CheckConstraint(
            "match_type IN ('text_exact', 'text_winnowing', 'image_sha256', 'image_perceptual')",
            name="ck_similarity_matches_match_type_valid",
        ),
        sa.CheckConstraint(
            "similarity_percent >= 0 AND similarity_percent <= 100",
            name="ck_similarity_matches_percent_range",
        ),
    )
    op.create_index("idx_sim_matches_result", "similarity_matches", ["similarity_result_id"])


def downgrade() -> None:
    """Revert Phase 10 similarity tables and columns cleanly."""
    op.drop_index("idx_sim_matches_result", table_name="similarity_matches")
    op.drop_table("similarity_matches")

    op.drop_index("idx_sim_results_ws_version", table_name="similarity_results")
    op.drop_index("uq_sim_results_version_active", table_name="similarity_results")
    op.drop_table("similarity_results")

    op.drop_index("idx_fp_source", table_name="document_fingerprints")
    op.drop_index("idx_fp_hash", table_name="document_fingerprints")
    op.drop_index("idx_fp_workspace_hash", table_name="document_fingerprints")
    op.drop_table("document_fingerprints")

    op.execute("DROP INDEX IF EXISTS idx_ref_docs_title_trgm")
    op.drop_index("idx_ref_docs_ws_sha256", table_name="reference_documents")
    op.drop_index("idx_ref_docs_ws_active", table_name="reference_documents")
    op.drop_table("reference_documents")

    op.drop_column("document_versions", "embedded_image_hashes_json")
    op.drop_column("document_versions", "extracted_meta_json")

    op.drop_column("campaigns", "similarity_author_visible")
    op.drop_column("campaigns", "similarity_exclude_references")
    op.drop_column("campaigns", "similarity_exclude_quotes")
