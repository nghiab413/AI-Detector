"""Extend analyses for DocumentVersion v2 runs/EXIF/ELA & add revision_suggestions.

Revision ID: 0010_phase9_ai_core_v2
Revises: 0009_phase8_jobs_notifications
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0010_phase9_ai_core_v2"
down_revision: str | None = "0009_phase8_jobs_notifications"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade `analyses` for DocumentVersion v2 and create `revision_suggestions`."""
    op.alter_column(
        "analyses", "file_id", existing_type=postgresql.UUID(as_uuid=True), nullable=True
    )
    op.drop_index("uq_analyses_file_algo", table_name="analyses")

    op.add_column(
        "analyses",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.add_column(
        "analyses",
        sa.Column(
            "document_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
            nullable=True,
        ),
    )
    op.add_column(
        "analyses",
        sa.Column("run_no", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("analyses", sa.Column("model_used", sa.String(64), nullable=True))
    op.add_column(
        "analyses",
        sa.Column(
            "exif_tree_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column("analyses", sa.Column("ela_artifact_key", sa.Text(), nullable=True))
    op.add_column(
        "analyses",
        sa.Column(
            "extracted_doc_meta_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )

    op.create_check_constraint("ck_analyses_run_no_positive", "analyses", "run_no >= 1")
    op.create_check_constraint(
        "ck_analyses_target_present",
        "analyses",
        "file_id IS NOT NULL OR document_version_id IS NOT NULL",
    )

    op.create_index(
        "uq_analyses_file_algo",
        "analyses",
        ["file_id", "algorithm_version"],
        unique=True,
        postgresql_where=sa.text("file_id IS NOT NULL AND status IN ('queued', 'running', 'done')"),
    )
    op.create_index(
        "uq_analyses_version_run_no",
        "analyses",
        ["document_version_id", "run_no"],
        unique=True,
        postgresql_where=sa.text("document_version_id IS NOT NULL"),
    )
    op.create_index(
        "uq_analyses_version_active",
        "analyses",
        ["document_version_id"],
        unique=True,
        postgresql_where=sa.text(
            "document_version_id IS NOT NULL AND status IN ('queued', 'running')"
        ),
    )
    op.create_index(
        "idx_analyses_ws_version",
        "analyses",
        ["workspace_id", "document_version_id"],
        postgresql_where=sa.text("document_version_id IS NOT NULL"),
    )

    op.create_table(
        "revision_suggestions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "analysis_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("analyses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("span_index", sa.Integer(), nullable=True),
        sa.Column("span_start", sa.Integer(), nullable=True),
        sa.Column("span_end", sa.Integer(), nullable=True),
        sa.Column("span_quote", sa.Text(), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column(
            "suggestions_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "self_check_questions_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("is_fallback", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "idx_rev_sugg_analysis_idx", "revision_suggestions", ["analysis_id", "span_index"]
    )
    op.create_index(
        "idx_rev_sugg_owner_analysis", "revision_suggestions", ["owner_id", "analysis_id"]
    )


def downgrade() -> None:
    """Revert Phase 9 schema additions cleanly back to Phase 8."""
    op.drop_index("idx_rev_sugg_owner_analysis", table_name="revision_suggestions")
    op.drop_index("idx_rev_sugg_analysis_idx", table_name="revision_suggestions")
    op.drop_table("revision_suggestions")

    op.drop_index("idx_analyses_ws_version", table_name="analyses")
    op.drop_index("uq_analyses_version_active", table_name="analyses")
    op.drop_index("uq_analyses_version_run_no", table_name="analyses")
    op.drop_index("uq_analyses_file_algo", table_name="analyses")

    op.drop_constraint("ck_analyses_target_present", "analyses", type_="check")
    op.drop_constraint("ck_analyses_run_no_positive", "analyses", type_="check")

    op.drop_column("analyses", "extracted_doc_meta_json")
    op.drop_column("analyses", "ela_artifact_key")
    op.drop_column("analyses", "exif_tree_json")
    op.drop_column("analyses", "model_used")
    op.drop_column("analyses", "run_no")
    op.drop_column("analyses", "document_version_id")
    op.drop_column("analyses", "workspace_id")

    op.execute(sa.text("DELETE FROM analyses WHERE file_id IS NULL"))
    op.alter_column(
        "analyses", "file_id", existing_type=postgresql.UUID(as_uuid=True), nullable=False
    )
    op.create_index(
        "uq_analyses_file_algo",
        "analyses",
        ["file_id", "algorithm_version"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running', 'done')"),
    )
