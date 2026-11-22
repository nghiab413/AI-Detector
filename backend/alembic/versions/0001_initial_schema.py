"""Initial PostgreSQL schema for all 8 core AIDetector tables.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-11-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _create_users_and_tokens() -> None:
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.String(length=16), server_default="user", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("daily_token_used", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "daily_token_reset_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('user', 'admin')", name="ck_users_role_valid"),
        sa.CheckConstraint("daily_token_used >= 0", name="ck_users_daily_token_used_non_negative"),
    )
    op.create_index("uq_users_email_lower", "users", [sa.text("LOWER(email)")], unique=True)

    op.create_table(
        "refresh_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("family_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "replaced_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("refresh_tokens.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("ip_hash", sa.String(length=64), nullable=True),
        sa.Column("user_agent_short", sa.String(length=160), nullable=True),
    )
    op.create_index("idx_refresh_tokens_user_id", "refresh_tokens", ["user_id"])
    op.create_index("idx_refresh_tokens_family_id", "refresh_tokens", ["family_id"])
    op.create_index("idx_refresh_tokens_expires_at", "refresh_tokens", ["expires_at"])


def _create_files_and_analyses() -> None:
    op.create_table(
        "files",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("object_key", sa.String(length=255), nullable=False, unique=True),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("declared_mime", sa.String(length=128), nullable=False),
        sa.Column("detected_mime", sa.String(length=128), nullable=True),
        sa.Column("file_category", sa.String(length=16), nullable=False),
        sa.Column("declared_size", sa.BigInteger(), nullable=False),
        sa.Column("actual_size", sa.BigInteger(), nullable=True),
        sa.Column("etag", sa.String(length=128), nullable=True),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("reject_reason", sa.String(length=255), nullable=True),
        sa.Column("extracted_meta", postgresql.JSONB(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "file_category IN ('image', 'pdf', 'docx')", name="ck_files_file_category_valid"
        ),
        sa.CheckConstraint("declared_size > 0", name="ck_files_declared_size_positive"),
        sa.CheckConstraint(
            "actual_size IS NULL OR actual_size > 0", name="ck_files_actual_size_positive_or_null"
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'uploaded', 'validating', 'ready', 'rejected')",
            name="ck_files_status_valid",
        ),
    )
    op.create_index("idx_files_owner_created", "files", ["owner_id", sa.text("created_at DESC")])
    op.create_index("idx_files_owner_status", "files", ["owner_id", "status"])
    op.create_index("idx_files_owner_sha256", "files", ["owner_id", "sha256"])
    op.create_index("idx_files_expires_at", "files", ["expires_at"])

    op.create_table(
        "analyses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "file_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("files.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("algorithm_version", sa.String(length=32), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="queued", nullable=False),
        sa.Column("progress", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("ai_probability", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("manipulation_probability", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("confidence", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("verdict_level", sa.String(length=16), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column(
            "remediation",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "limitations",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "suspicious_spans",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "derived_artifacts",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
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
            "status IN ('queued', 'running', 'done', 'failed')", name="ck_analyses_status_valid"
        ),
        sa.CheckConstraint("progress BETWEEN 0 AND 100", name="ck_analyses_progress_range"),
        sa.CheckConstraint(
            "ai_probability IS NULL OR (ai_probability >= 0 AND ai_probability <= 100)",
            name="ck_analyses_ai_probability_range",
        ),
        sa.CheckConstraint(
            "manipulation_probability IS NULL OR "
            "(manipulation_probability >= 0 AND manipulation_probability <= 100)",
            name="ck_analyses_manipulation_probability_range",
        ),
        sa.CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 100)",
            name="ck_analyses_confidence_range",
        ),
        sa.CheckConstraint(
            "verdict_level IS NULL OR verdict_level IN ('low', 'medium', 'high')",
            name="ck_analyses_verdict_level_valid",
        ),
    )
    op.create_index(
        "uq_analyses_file_algo",
        "analyses",
        ["file_id", "algorithm_version"],
        unique=True,
        postgresql_where=sa.text("status IN ('queued', 'running', 'done')"),
    )
    op.create_index(
        "idx_analyses_owner_created", "analyses", ["owner_id", sa.text("created_at DESC")]
    )
    op.create_index("idx_analyses_owner_status", "analyses", ["owner_id", "status"])
    op.create_index(
        "idx_analyses_cache_lookup",
        "analyses",
        ["owner_id", "content_sha256", "algorithm_version"],
        postgresql_where=sa.text("status = 'done'"),
    )


def _create_signals_chat_and_audit() -> None:
    op.create_table(
        "analysis_signals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "analysis_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("analyses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("signal_name", sa.String(length=64), nullable=False),
        sa.Column("target_axis", sa.String(length=16), nullable=False),
        sa.Column("value", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("weight", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column(
            "effective_weight",
            sa.Numeric(precision=5, scale=4),
            server_default="0",
            nullable=False,
        ),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column(
            "details", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "target_axis IN ('ai', 'manipulation', 'both')",
            name="ck_analysis_signals_target_axis_valid",
        ),
        sa.CheckConstraint(
            "value IS NULL OR (value >= 0 AND value <= 1)", name="ck_analysis_signals_value_range"
        ),
        sa.CheckConstraint("weight >= 0 AND weight <= 1", name="ck_analysis_signals_weight_range"),
        sa.CheckConstraint(
            "effective_weight >= 0 AND effective_weight <= 1",
            name="ck_analysis_signals_effective_weight_range",
        ),
        sa.CheckConstraint(
            "status IN ('ok', 'n/a', 'error')", name="ck_analysis_signals_status_valid"
        ),
        sa.CheckConstraint(
            "duration_ms IS NULL OR duration_ms >= 0",
            name="ck_analysis_signals_duration_non_negative",
        ),
        sa.UniqueConstraint(
            "analysis_id", "signal_name", name="uq_analysis_signals_analysis_signal"
        ),
    )
    op.create_index(
        "idx_analysis_signals_owner_analysis", "analysis_signals", ["owner_id", "analysis_id"]
    )

    op.create_table(
        "chat_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "analysis_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("analyses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=120), server_default="Hỏi đáp kết quả", nullable=False),
        sa.Column("message_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "message_count >= 0", name="ck_chat_sessions_message_count_non_negative"
        ),
    )
    op.create_index(
        "idx_chat_sessions_owner_analysis", "chat_sessions", ["owner_id", "analysis_id"]
    )
    op.create_index(
        "idx_chat_sessions_owner_updated", "chat_sessions", ["owner_id", sa.text("updated_at DESC")]
    )

    op.create_table(
        "chat_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("chat_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("truncated", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("token_count", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('user', 'assistant')", name="ck_chat_messages_role_valid"),
        sa.CheckConstraint(
            "token_count IS NULL OR token_count >= 0",
            name="ck_chat_messages_token_count_non_negative",
        ),
    )
    op.create_index(
        "idx_chat_messages_owner_session_created",
        "chat_messages",
        ["owner_id", "session_id", "created_at"],
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "actor_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("resource_type", sa.String(length=32), nullable=True),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("ip_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "metadata", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "outcome IN ('success', 'failure', 'blocked')", name="ck_audit_logs_outcome_valid"
        ),
    )
    op.create_index(
        "idx_audit_logs_actor_created",
        "audit_logs",
        ["actor_user_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_audit_logs_event_created",
        "audit_logs",
        ["event_type", sa.text("created_at DESC")],
    )


def upgrade() -> None:
    """Create all 8 initial tables, constraints, and indexes."""
    _create_users_and_tokens()
    _create_files_and_analyses()
    _create_signals_chat_and_audit()


def downgrade() -> None:
    """Drop all 8 tables in reverse dependency order."""
    op.drop_table("audit_logs")
    op.drop_table("chat_messages")
    op.drop_table("chat_sessions")
    op.drop_table("analysis_signals")
    op.drop_table("analyses")
    op.drop_table("files")
    op.drop_table("refresh_tokens")
    op.drop_table("users")
