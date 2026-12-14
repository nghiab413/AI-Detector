"""Alembic migration 0015: drop ON DELETE SET NULL FKs on immutable audit_logs."""

from collections.abc import Sequence

from alembic import op

revision: str = "0015_phase14_audit_immutable"
down_revision: str | None = "0014_phase13_admin_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # audit_logs is append-only (enforced by trg_audit_logs_immutable & hash-chain).
    # Dropping ON DELETE SET NULL FKs ensures account/workspace deletion never mutates
    # historical audit entries or breaks the SHA-256 hash chain.
    op.execute(
        "ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS fk_audit_logs_actor_user_id_users;"
    )
    op.execute(
        "ALTER TABLE audit_logs DROP CONSTRAINT IF EXISTS fk_audit_logs_workspace_id_workspaces;"
    )


def downgrade() -> None:
    op.create_foreign_key(
        "fk_audit_logs_actor_user_id_users",
        "audit_logs",
        "users",
        ["actor_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_audit_logs_workspace_id_workspaces",
        "audit_logs",
        "workspaces",
        ["workspace_id"],
        ["id"],
        ondelete="SET NULL",
    )
