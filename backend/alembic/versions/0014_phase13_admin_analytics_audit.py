"""Alembic migration 0014: Phase 13 immutable audit_logs trigger, hash-chain, system_settings & analytics indexes."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_phase13_admin_audit"
down_revision: str | None = "0013_phase12_sharing_export_api"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 1. Extend audit_logs with workspace_id, before/after JSONB diffs, and hash-chain columns
    op.add_column(
        "audit_logs",
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column("audit_logs", sa.Column("before_json", postgresql.JSONB(), nullable=True))
    op.add_column("audit_logs", sa.Column("after_json", postgresql.JSONB(), nullable=True))
    op.add_column("audit_logs", sa.Column("prev_hash", sa.String(length=64), nullable=True))
    op.add_column("audit_logs", sa.Column("entry_hash", sa.String(length=64), nullable=True))

    op.create_index(
        "idx_audit_logs_ws_created",
        "audit_logs",
        ["workspace_id", sa.text("created_at DESC")],
    )
    op.create_index(
        "idx_audit_logs_resource_created",
        "audit_logs",
        ["resource_type", "resource_id", sa.text("created_at DESC")],
    )

    # 2. Database-enforced immutability trigger on audit_logs (blocks UPDATE and DELETE)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION forbid_audit_log_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'audit_logs is append-only; UPDATE and DELETE are forbidden'
                USING ERRCODE = '42501';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_logs_immutable
            BEFORE UPDATE OR DELETE ON audit_logs
            FOR EACH ROW
            EXECUTE FUNCTION forbid_audit_log_mutation();
        """
    )

    # 3. Extend system_settings with updated_by audit actor FK
    op.add_column(
        "system_settings",
        sa.Column(
            "updated_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )

    # 4. Analytics query indexes
    op.create_index(
        "idx_documents_ws_created_active",
        "documents",
        ["workspace_id", sa.text("created_at DESC")],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "idx_jobs_queue_status_created",
        "jobs",
        ["queue_name", "status", sa.text("created_at DESC")],
    )


def downgrade() -> None:
    op.drop_index("idx_jobs_queue_status_created", table_name="jobs")
    op.drop_index("idx_documents_ws_created_active", table_name="documents")
    op.drop_column("system_settings", "updated_by")

    op.execute("DROP TRIGGER IF EXISTS trg_audit_logs_immutable ON audit_logs;")
    op.execute("DROP FUNCTION IF EXISTS forbid_audit_log_mutation();")

    op.drop_index("idx_audit_logs_resource_created", table_name="audit_logs")
    op.drop_index("idx_audit_logs_ws_created", table_name="audit_logs")
    op.drop_column("audit_logs", "entry_hash")
    op.drop_column("audit_logs", "prev_hash")
    op.drop_column("audit_logs", "after_json")
    op.drop_column("audit_logs", "before_json")
    op.drop_column("audit_logs", "workspace_id")
