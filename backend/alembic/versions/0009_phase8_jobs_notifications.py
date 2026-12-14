"""Create jobs queue tracking table and notifications digested_at support (Phase 8).

Revision ID: 0009_phase8_jobs_notifications
Revises: 0008_phase7_documents
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0009_phase8_jobs_notifications"
down_revision: str | None = "0008_phase7_documents"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create Phase 8 `jobs` table and add `notifications.digested_at`."""
    op.create_table(
        "jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("queue_name", sa.String(16), nullable=False),
        sa.Column("job_type", sa.String(48), nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("resource_type", sa.String(48), nullable=False),
        sa.Column("resource_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("progress", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("attempts", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.SmallInteger(), nullable=False, server_default="3"),
        sa.Column("dead_lettered", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("idempotency_key", sa.String(160), nullable=True),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "payload_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("result_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("queue_name IN ('analysis', 'default')", name="ck_jobs_valid_queue"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
            name="ck_jobs_valid_status",
        ),
        sa.CheckConstraint("progress BETWEEN 0 AND 100", name="ck_jobs_progress_range"),
        sa.CheckConstraint("attempts >= 0", name="ck_jobs_attempts_non_negative"),
        sa.CheckConstraint("max_attempts >= 1", name="ck_jobs_max_attempts_positive"),
    )
    op.create_index(
        "uq_jobs_active_idempotency",
        "jobs",
        ["idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL AND status IN ('queued', 'running')"),
    )
    op.create_index(
        "idx_jobs_creator_created",
        "jobs",
        ["created_by", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_jobs_ws_status_created",
        "jobs",
        ["workspace_id", "status", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_jobs_resource_created",
        "jobs",
        ["resource_type", "resource_id", sa.text("created_at DESC")],
    )
    op.create_index("idx_jobs_stale_running", "jobs", ["status", "updated_at"])

    op.add_column(
        "notifications",
        sa.Column("digested_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "idx_notifications_pending_digest",
        "notifications",
        ["user_id", "created_at"],
        postgresql_where=sa.text("digested_at IS NULL AND read_at IS NULL"),
    )


def downgrade() -> None:
    """Reverse Phase 8 `notifications.digested_at` and `jobs` table cleanly."""
    op.drop_index("idx_notifications_pending_digest", table_name="notifications")
    op.drop_column("notifications", "digested_at")

    op.drop_index("idx_jobs_stale_running", table_name="jobs")
    op.drop_index("idx_jobs_resource_created", table_name="jobs")
    op.drop_index("idx_jobs_ws_status_created", table_name="jobs")
    op.drop_index("idx_jobs_creator_created", table_name="jobs")
    op.drop_index("uq_jobs_active_idempotency", table_name="jobs")
    op.drop_table("jobs")
