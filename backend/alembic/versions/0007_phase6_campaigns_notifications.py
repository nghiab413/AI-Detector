"""Create campaigns and notifications tables and seed upload cap (Phase 6).

Revision ID: 0007_phase6_campaigns
Revises: 0006_phase5_workspace_invites
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0007_phase6_campaigns"
down_revision: str | None = "0006_phase5_workspace_invites"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create Phase 6 tables (`campaigns`, `notifications`) and upload size cap setting."""
    op.create_table(
        "campaigns",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="draft", nullable=False),
        sa.Column("start_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deadline", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "allow_late_submission",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("allowed_mime_types", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("max_file_size_mb", sa.SmallInteger(), server_default="20", nullable=False),
        sa.Column(
            "max_files_per_submission",
            sa.SmallInteger(),
            server_default="5",
            nullable=False,
        ),
        sa.Column(
            "allow_resubmission",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column("max_resubmissions", sa.SmallInteger(), server_default="3", nullable=False),
        sa.Column("auto_scan", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("ai_flag_threshold", sa.SmallInteger(), server_default="70", nullable=False),
        sa.Column(
            "similarity_flag_threshold",
            sa.SmallInteger(),
            server_default="40",
            nullable=False,
        ),
        sa.Column("appeal_window_days", sa.SmallInteger(), server_default="7", nullable=False),
        sa.Column("color", sa.String(length=24), server_default="indigo", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_by",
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
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'open', 'closed', 'archived')",
            name="ck_campaigns_status_valid",
        ),
        sa.CheckConstraint(
            "start_at <= deadline AND deadline <= end_at",
            name="ck_campaigns_time_order",
        ),
        sa.CheckConstraint(
            "max_file_size_mb BETWEEN 1 AND 100",
            name="ck_campaigns_max_file_size_mb_range",
        ),
        sa.CheckConstraint(
            "max_files_per_submission BETWEEN 1 AND 20",
            name="ck_campaigns_max_files_range",
        ),
        sa.CheckConstraint(
            "max_resubmissions BETWEEN 0 AND 50",
            name="ck_campaigns_max_resubmissions_range",
        ),
        sa.CheckConstraint(
            "ai_flag_threshold BETWEEN 0 AND 100",
            name="ck_campaigns_ai_threshold_range",
        ),
        sa.CheckConstraint(
            "similarity_flag_threshold BETWEEN 0 AND 100",
            name="ck_campaigns_similarity_threshold_range",
        ),
        sa.CheckConstraint(
            "appeal_window_days IN (0, 7, 14)",
            name="ck_campaigns_appeal_window_valid",
        ),
        sa.CheckConstraint(
            "color IN ('indigo', 'teal', 'amber', 'rose', 'emerald', 'sky', 'violet', 'slate')",
            name="ck_campaigns_color_valid",
        ),
        sa.CheckConstraint("version >= 1", name="ck_campaigns_version_positive"),
    )
    op.create_index(
        "idx_campaigns_ws_status_start",
        "campaigns",
        ["workspace_id", "status", "start_at"],
    )
    op.create_index("idx_campaigns_ws_deadline", "campaigns", ["workspace_id", "deadline"])
    op.create_index("idx_campaigns_ws_end", "campaigns", ["workspace_id", "end_at"])

    op.create_table(
        "notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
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
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("link_path", sa.String(length=255), nullable=True),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("dedupe_key", sa.String(length=160), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "idx_notifications_user_read_created",
        "notifications",
        ["user_id", "read_at", sa.desc("created_at")],
    )
    op.create_index(
        "uq_notifications_user_dedupe",
        "notifications",
        ["user_id", "dedupe_key"],
        unique=True,
        postgresql_where=sa.text("dedupe_key IS NOT NULL"),
    )

    op.execute(
        sa.text(
            "INSERT INTO system_settings (key, value_json) "
            "VALUES ('max_upload_size_mb', '{\"value\": 20}'::jsonb) "
            "ON CONFLICT (key) DO NOTHING"
        )
    )


def downgrade() -> None:
    """Revert Phase 6 tables cleanly."""
    op.execute(sa.text("DELETE FROM system_settings WHERE key = 'max_upload_size_mb'"))
    op.drop_index("uq_notifications_user_dedupe", table_name="notifications")
    op.drop_index("idx_notifications_user_read_created", table_name="notifications")
    op.drop_table("notifications")
    op.drop_index("idx_campaigns_ws_end", table_name="campaigns")
    op.drop_index("idx_campaigns_ws_deadline", table_name="campaigns")
    op.drop_index("idx_campaigns_ws_status_start", table_name="campaigns")
    op.drop_table("campaigns")
