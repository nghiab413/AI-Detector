"""Remove manipulation detection axis and enforce AI-only analysis signals (v2 Phase 1).

Revision ID: 0002_remove_manipulation_axis
Revises: 0001_initial_schema
Create Date: 2026-12-06
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002_remove_manipulation_axis"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Drop manipulation_probability, prune manipulation signals, and enforce target_axis='ai'."""
    op.execute(sa.text("DELETE FROM analysis_signals WHERE target_axis = 'manipulation'"))
    op.execute(sa.text("UPDATE analysis_signals SET target_axis = 'ai' WHERE target_axis = 'both'"))
    op.drop_constraint("ck_analysis_signals_target_axis_valid", "analysis_signals", type_="check")
    op.create_check_constraint(
        "ck_analysis_signals_target_axis_valid",
        "analysis_signals",
        "target_axis = 'ai'",
    )
    op.drop_constraint("ck_analyses_manipulation_probability_range", "analyses", type_="check")
    op.drop_column("analyses", "manipulation_probability")


def downgrade() -> None:
    """Restore manipulation_probability column and original target_axis check constraint."""
    op.add_column(
        "analyses",
        sa.Column("manipulation_probability", sa.Numeric(precision=5, scale=2), nullable=True),
    )
    op.create_check_constraint(
        "ck_analyses_manipulation_probability_range",
        "analyses",
        "manipulation_probability IS NULL OR "
        "(manipulation_probability >= 0 AND manipulation_probability <= 100)",
    )
    op.drop_constraint("ck_analysis_signals_target_axis_valid", "analysis_signals", type_="check")
    op.create_check_constraint(
        "ck_analysis_signals_target_axis_valid",
        "analysis_signals",
        "target_axis IN ('ai', 'manipulation', 'both')",
    )
