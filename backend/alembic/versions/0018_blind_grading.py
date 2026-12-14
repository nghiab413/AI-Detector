"""Add `blind_grading` toggle on campaigns for anonymized review queue grading.

Revision ID: 0018_blind_grading
Revises: 0017_template_exclusion
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0018_blind_grading"
down_revision: str | None = "0017_template_exclusion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add `blind_grading` boolean flag on `campaigns`."""
    op.add_column(
        "campaigns",
        sa.Column(
            "blind_grading",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Drop `blind_grading` column from `campaigns`."""
    op.drop_column("campaigns", "blind_grading")
