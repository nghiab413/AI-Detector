"""Add workspace metadata fields and workspace_invites table (Phase 5).

Revision ID: 0006_phase5_workspace_invites
Revises: 0005_phase4_oauth
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0006_phase5_workspace_invites"
down_revision: str | None = "0005_phase4_oauth"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Extend workspaces table and create workspace_invites with atomic bounds."""
    op.add_column(
        "workspaces",
        sa.Column("workspace_type", sa.String(length=24), server_default="team", nullable=False),
    )
    op.add_column(
        "workspaces",
        sa.Column(
            "timezone",
            sa.String(length=64),
            server_default="Asia/Ho_Chi_Minh",
            nullable=False,
        ),
    )
    op.add_column("workspaces", sa.Column("cover_object_key", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_workspaces_type_valid",
        "workspaces",
        "workspace_type IN ('class', 'department', 'team')",
    )

    op.create_table(
        "workspace_invites",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("invite_type", sa.String(length=16), nullable=False),
        sa.Column("target_email", sa.String(length=320), nullable=True),
        sa.Column("token_or_code_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("code_hint", sa.String(length=16), nullable=True),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("max_uses", sa.Integer(), server_default="1", nullable=False),
        sa.Column("use_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint(
            "invite_type IN ('email', 'code')",
            name="ck_workspace_invites_type_valid",
        ),
        sa.CheckConstraint(
            "role IN ('reviewer', 'author', 'member', 'guest')",
            name="ck_workspace_invites_role_valid",
        ),
        sa.CheckConstraint(
            "max_uses BETWEEN 1 AND 500",
            name="ck_workspace_invites_max_uses_range",
        ),
        sa.CheckConstraint(
            "use_count >= 0 AND use_count <= max_uses",
            name="ck_workspace_invites_use_count_bounds",
        ),
    )
    op.create_index(
        "idx_workspace_invites_ws_created",
        "workspace_invites",
        ["workspace_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_workspace_invites_ws_type",
        "workspace_invites",
        ["workspace_id", "invite_type"],
    )


def downgrade() -> None:
    """Drop workspace_invites table and Phase 5 workspace metadata columns."""
    op.drop_index("idx_workspace_invites_ws_type", table_name="workspace_invites")
    op.drop_index("idx_workspace_invites_ws_created", table_name="workspace_invites")
    op.drop_table("workspace_invites")
    op.drop_constraint("ck_workspaces_type_valid", "workspaces", type_="check")
    op.drop_column("workspaces", "cover_object_key")
    op.drop_column("workspaces", "timezone")
    op.drop_column("workspaces", "workspace_type")
