"""Add oauth_identities table and make users.password_hash nullable for OAuth accounts.

Revision ID: 0005_phase4_oauth
Revises: 0004_phase3_auth_v2_profile
Create Date: 2026-12-07
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0005_phase4_oauth"
down_revision: str | None = "0004_phase3_auth_v2_profile"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Create oauth_identities and allow NULL password_hash for OAuth-provisioned users."""
    op.alter_column("users", "password_hash", existing_type=sa.Text(), nullable=True)

    op.create_table(
        "oauth_identities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_user_id", sa.String(length=255), nullable=False),
        sa.Column("email_at_link", sa.String(length=320), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("provider IN ('google', 'facebook')", name="ck_oauth_provider_valid"),
        sa.UniqueConstraint("provider", "provider_user_id", name="uq_oauth_provider_subject"),
        sa.UniqueConstraint("user_id", "provider", name="uq_oauth_user_provider"),
    )
    op.create_index("idx_oauth_identities_user_id", "oauth_identities", ["user_id"])


def downgrade() -> None:
    """Drop oauth_identities and restore non-null constraint on users.password_hash."""
    op.drop_index("idx_oauth_identities_user_id", table_name="oauth_identities")
    op.drop_table("oauth_identities")
    op.execute(sa.text("DELETE FROM users WHERE password_hash IS NULL"))
    op.alter_column("users", "password_hash", existing_type=sa.Text(), nullable=False)
