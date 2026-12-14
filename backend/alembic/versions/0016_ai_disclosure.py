"""Add AI Disclosure columns on campaigns and files.

Revision ID: 0016_ai_disclosure
Revises: 0015_phase14_audit_immutable
Create Date: 2026-12-14
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0016_ai_disclosure"
down_revision: str | None = "0015_phase14_audit_immutable"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add `require_ai_disclosure` to campaigns and author disclosure fields to files."""
    op.add_column(
        "campaigns",
        sa.Column(
            "require_ai_disclosure",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )

    op.add_column(
        "files",
        sa.Column("ai_disclosure_level", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "files",
        sa.Column("ai_disclosure_tools", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "files",
        sa.Column("ai_disclosure_note", sa.Text(), nullable=True),
    )
    op.add_column(
        "files",
        sa.Column("ai_disclosed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_files_ai_disclosure_level_valid",
        "files",
        (
            "ai_disclosure_level IS NULL OR ai_disclosure_level IN "
            "('none', 'grammar_only', 'outline_brainstorm', 'assisted_draft', 'co_authored')"
        ),
    )

    op.add_column(
        "document_versions",
        sa.Column("ai_disclosure_level", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "document_versions",
        sa.Column("ai_disclosure_tools", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "document_versions",
        sa.Column("ai_disclosure_note", sa.Text(), nullable=True),
    )
    op.add_column(
        "document_versions",
        sa.Column("ai_disclosed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_document_versions_ai_disclosure_level_valid",
        "document_versions",
        (
            "ai_disclosure_level IS NULL OR ai_disclosure_level IN "
            "('none', 'grammar_only', 'outline_brainstorm', 'assisted_draft', 'co_authored')"
        ),
    )


def downgrade() -> None:
    """Revert AI Disclosure columns and check constraints."""
    op.drop_constraint(
        "ck_document_versions_ai_disclosure_level_valid", "document_versions", type_="check"
    )
    op.drop_column("document_versions", "ai_disclosed_at")
    op.drop_column("document_versions", "ai_disclosure_note")
    op.drop_column("document_versions", "ai_disclosure_tools")
    op.drop_column("document_versions", "ai_disclosure_level")
    op.drop_constraint("ck_files_ai_disclosure_level_valid", "files", type_="check")
    op.drop_column("files", "ai_disclosed_at")
    op.drop_column("files", "ai_disclosure_note")
    op.drop_column("files", "ai_disclosure_tools")
    op.drop_column("files", "ai_disclosure_level")
    op.drop_column("campaigns", "require_ai_disclosure")
