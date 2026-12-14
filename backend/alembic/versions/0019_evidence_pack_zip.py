"""Allow `evidence_zip` export_type on export_artifacts for Campaign Evidence Packs.

Revision ID: 0019_evidence_pack_zip
Revises: 0018_blind_grading
Create Date: 2026-12-14
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0019_evidence_pack_zip"
down_revision: str | None = "0018_blind_grading"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Expand `ck_export_artifacts_type_valid` check constraint to include `evidence_zip`."""
    op.drop_constraint("ck_export_artifacts_type_valid", "export_artifacts", type_="check")
    op.create_check_constraint(
        "ck_export_artifacts_type_valid",
        "export_artifacts",
        "export_type IN ('pdf_report', 'csv_summary', 'xlsx_summary', 'evidence_zip')",
    )


def downgrade() -> None:
    """Restore original `ck_export_artifacts_type_valid` check constraint."""
    op.drop_constraint("ck_export_artifacts_type_valid", "export_artifacts", type_="check")
    op.create_check_constraint(
        "ck_export_artifacts_type_valid",
        "export_artifacts",
        "export_type IN ('pdf_report', 'csv_summary', 'xlsx_summary')",
    )
