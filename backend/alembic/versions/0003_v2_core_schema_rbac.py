"""Add v2 user profile/RBAC fields and core workspaces/workspace_members tables (Phase 2).

Revision ID: 0003_v2_core_schema_rbac
Revises: 0002_remove_manipulation_axis
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0003_v2_core_schema_rbac"
down_revision: str | None = "0002_remove_manipulation_axis"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Extend users table for v2 RBAC/profile and create workspaces & workspace_members."""
    op.add_column(
        "users",
        sa.Column("system_role", sa.String(length=16), server_default="user", nullable=False),
    )
    op.add_column("users", sa.Column("display_name", sa.String(length=120), nullable=True))
    op.add_column("users", sa.Column("avatar_object_key", sa.Text(), nullable=True))
    op.add_column(
        "users",
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column(
            "timezone",
            sa.String(length=64),
            server_default="Asia/Ho_Chi_Minh",
            nullable=False,
        ),
    )
    op.add_column(
        "users",
        sa.Column("locale", sa.String(length=16), server_default="vi", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column("status", sa.String(length=16), server_default="active", nullable=False),
    )
    op.add_column(
        "users",
        sa.Column(
            "notification_prefs",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
    )

    op.execute(sa.text("UPDATE users SET system_role = role"))
    op.execute(
        sa.text("UPDATE users SET status = CASE WHEN is_active THEN 'active' ELSE 'locked' END")
    )

    op.create_check_constraint(
        "ck_users_system_role_valid",
        "users",
        "system_role IN ('user', 'admin')",
    )
    op.create_check_constraint(
        "ck_users_status_valid",
        "users",
        "status IN ('active', 'locked', 'deleted')",
    )

    op.create_table(
        "workspaces",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=80), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "allow_cross_workspace_matching",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "default_ai_flag_threshold",
            sa.SmallInteger(),
            server_default="70",
            nullable=False,
        ),
        sa.Column(
            "default_similarity_flag_threshold",
            sa.SmallInteger(),
            server_default="40",
            nullable=False,
        ),
        sa.Column(
            "retention_days",
            sa.SmallInteger(),
            server_default="30",
            nullable=False,
        ),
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
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "default_ai_flag_threshold BETWEEN 0 AND 100",
            name="ck_workspaces_default_ai_flag_threshold_range",
        ),
        sa.CheckConstraint(
            "default_similarity_flag_threshold BETWEEN 0 AND 100",
            name="ck_workspaces_default_similarity_flag_threshold_range",
        ),
        sa.CheckConstraint(
            "retention_days BETWEEN 7 AND 90",
            name="ck_workspaces_retention_days_range",
        ),
    )
    op.create_index("idx_workspaces_created_by", "workspaces", ["created_by"])

    op.create_table(
        "workspace_members",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column(
            "is_owner",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('reviewer', 'author', 'member', 'guest')",
            name="ck_workspace_members_role_valid",
        ),
        sa.CheckConstraint(
            "NOT is_owner OR role = 'reviewer'",
            name="ck_workspace_members_owner_must_be_reviewer",
        ),
        sa.UniqueConstraint("workspace_id", "user_id", name="uq_workspace_members_ws_user"),
    )
    op.create_index(
        "idx_workspace_members_user_ws", "workspace_members", ["user_id", "workspace_id"]
    )


def downgrade() -> None:
    """Drop workspace tables and v2 user columns cleanly."""
    op.drop_index("idx_workspace_members_user_ws", table_name="workspace_members")
    op.drop_table("workspace_members")
    op.drop_index("idx_workspaces_created_by", table_name="workspaces")
    op.drop_table("workspaces")

    op.drop_constraint("ck_users_status_valid", "users", type_="check")
    op.drop_constraint("ck_users_system_role_valid", "users", type_="check")
    for col in (
        "notification_prefs",
        "status",
        "locale",
        "timezone",
        "email_verified_at",
        "avatar_object_key",
        "display_name",
        "system_role",
    ):
        op.drop_column("users", col)
