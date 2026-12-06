"""Add Phase 3 Auth v2 tokens, login activity events, profile fields, and system_settings.

Revision ID: 0004_phase3_auth_v2_profile
Revises: 0003_v2_core_schema_rbac
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0004_phase3_auth_v2_profile"
down_revision: str | None = "0003_v2_core_schema_rbac"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create Phase 3 tables and user profile columns with clean constraints and indexes."""
    op.add_column("users", sa.Column("bio", sa.Text(), nullable=True))
    op.add_column(
        "users",
        sa.Column("week_start", sa.String(length=16), server_default="auto", nullable=False),
    )
    op.create_check_constraint(
        "ck_users_week_start_valid",
        "users",
        "week_start IN ('auto', 'monday', 'sunday')",
    )

    op.create_table(
        "email_verification_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "idx_email_verif_user_created",
        "email_verification_tokens",
        ["user_id", sa.desc("created_at")],
    )
    op.create_index("idx_email_verif_expires_at", "email_verification_tokens", ["expires_at"])

    op.create_table(
        "password_reset_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "idx_pw_reset_user_created",
        "password_reset_tokens",
        ["user_id", sa.desc("created_at")],
    )
    op.create_index("idx_pw_reset_expires_at", "password_reset_tokens", ["expires_at"])

    op.create_table(
        "login_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("email_masked", sa.String(length=320), nullable=False),
        sa.Column(
            "method",
            sa.String(length=24),
            server_default="password",
            nullable=False,
        ),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("ip_hash", sa.String(length=64), nullable=True),
        sa.Column("region_approx", sa.String(length=120), nullable=True),
        sa.Column("device_summary", sa.String(length=120), nullable=True),
        sa.Column("user_agent_short", sa.String(length=160), nullable=True),
        sa.Column(
            "is_new_device",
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
            "method IN ('password', 'google', 'facebook')",
            name="ck_login_events_method_valid",
        ),
        sa.CheckConstraint(
            "outcome IN ('success', 'failed', 'locked')",
            name="ck_login_events_outcome_valid",
        ),
    )
    op.create_index(
        "idx_login_events_user_created",
        "login_events",
        ["user_id", sa.desc("created_at")],
    )
    op.create_index(
        "idx_login_events_created_at",
        "login_events",
        [sa.desc("created_at")],
    )

    op.create_table(
        "system_settings",
        sa.Column("key", sa.String(length=64), primary_key=True, nullable=False),
        sa.Column(
            "value_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.execute(
        sa.text(
            "INSERT INTO system_settings (key, value_json) "
            "VALUES ('registration_enabled', '{\"enabled\": true}'::jsonb) "
            "ON CONFLICT (key) DO NOTHING"
        )
    )


def downgrade() -> None:
    """Revert Phase 3 schema additions cleanly."""
    op.drop_table("system_settings")
    op.drop_index("idx_login_events_created_at", table_name="login_events")
    op.drop_index("idx_login_events_user_created", table_name="login_events")
    op.drop_table("login_events")
    op.drop_index("idx_pw_reset_expires_at", table_name="password_reset_tokens")
    op.drop_index("idx_pw_reset_user_created", table_name="password_reset_tokens")
    op.drop_table("password_reset_tokens")
    op.drop_index("idx_email_verif_expires_at", table_name="email_verification_tokens")
    op.drop_index("idx_email_verif_user_created", table_name="email_verification_tokens")
    op.drop_table("email_verification_tokens")
    op.drop_constraint("ck_users_week_start_valid", "users", type_="check")
    op.drop_column("users", "week_start")
    op.drop_column("users", "bio")
