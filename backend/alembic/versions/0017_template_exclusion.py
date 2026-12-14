"""Add `is_template_exclusion` flag to reference_documents for boilerplate exclusion.

Revision ID: 0017_template_exclusion
Revises: 0016_ai_disclosure
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017_template_exclusion"
down_revision: str | None = "0016_ai_disclosure"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add `is_template_exclusion` boolean flag on `reference_documents`."""
    op.add_column(
        "reference_documents",
        sa.Column(
            "is_template_exclusion",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Drop `is_template_exclusion` from `reference_documents`."""
    op.drop_column("reference_documents", "is_template_exclusion")
