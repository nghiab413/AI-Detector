"""Alembic migration 0012: Phase 11 Review Queue, Annotations, Templates & Appeals.

Revision ID: 0012_phase11_review_appeal
Revises: 0011_phase10_similarity
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0012_phase11_review_appeal"
down_revision: str | None = "0011_phase10_similarity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Extend documents with review assignment/locking and create Phase 11 tables."""
    op.add_column(
        "documents",
        sa.Column(
            "assigned_reviewer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "documents",
        sa.Column(
            "review_locked_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "documents",
        sa.Column("review_locked_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "idx_documents_ws_review_queue",
        "documents",
        ["workspace_id", "submission_status", "created_at"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "idx_documents_assigned_reviewer",
        "documents",
        ["workspace_id", "assigned_reviewer_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.create_table(
        "reviews",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reviewer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("decision", sa.String(length=24), nullable=False),
        sa.Column("previous_status", sa.String(length=24), nullable=False),
        sa.Column("resulting_status", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "is_admin_override",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision IN ('approved', 'rejected')",
            name="ck_reviews_decision_valid",
        ),
    )
    op.create_index(
        "idx_reviews_document_created",
        "reviews",
        ["document_id", "created_at"],
    )
    op.create_index(
        "idx_reviews_ws_reviewer",
        "reviews",
        ["workspace_id", "reviewer_id", "created_at"],
    )

    op.create_table(
        "review_notes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "author_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("visibility", sa.String(length=24), nullable=False),
        sa.Column("anchor_type", sa.String(length=16), nullable=False),
        sa.Column("anchor_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_edited", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("edited_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "deleted_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "visibility IN ('internal', 'author_visible')",
            name="ck_review_notes_visibility_valid",
        ),
        sa.CheckConstraint(
            "anchor_type IN ('general', 'text_offset', 'image_bbox')",
            name="ck_review_notes_anchor_type_valid",
        ),
    )
    op.create_index(
        "idx_review_notes_doc_vis",
        "review_notes",
        ["document_id", "visibility", "created_at"],
    )
    op.create_index("idx_review_notes_ws", "review_notes", ["workspace_id"])

    op.create_table(
        "review_note_revisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "note_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("review_notes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "actor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("previous_body", sa.Text(), nullable=False),
        sa.Column("new_body", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('edited', 'deleted')",
            name="ck_review_note_revisions_action_valid",
        ),
    )
    op.create_index(
        "idx_review_note_revisions_note",
        "review_note_revisions",
        ["note_id", "created_at"],
    )

    op.create_table(
        "review_note_templates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column(
            "default_visibility",
            sa.String(length=24),
            nullable=False,
            server_default="author_visible",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "default_visibility IN ('internal', 'author_visible')",
            name="ck_review_note_templates_visibility_valid",
        ),
    )
    op.create_index(
        "uq_review_note_templates_ws_title",
        "review_note_templates",
        ["workspace_id", sa.text("LOWER(title)")],
        unique=True,
    )

    op.create_table(
        "appeals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "review_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("reviews.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "author_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
        sa.Column(
            "resolved_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('open', 'upheld', 'overturned')",
            name="ck_appeals_status_valid",
        ),
    )
    op.create_index(
        "uq_appeals_document_open",
        "appeals",
        ["document_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )
    op.create_index("idx_appeals_review", "appeals", ["review_id"])
    op.create_index(
        "idx_appeals_ws_status",
        "appeals",
        ["workspace_id", "status", "created_at"],
    )

    op.create_table(
        "appeal_attachments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "appeal_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("appeals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("object_key", sa.Text(), nullable=False, unique=True),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("upload_status", sa.String(length=16), nullable=False, server_default="pending"),
        sa.Column("validation_error", sa.String(length=255), nullable=True),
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
            "size_bytes > 0 AND size_bytes <= 20971520",
            name="ck_appeal_attachments_size_valid",
        ),
        sa.CheckConstraint(
            "upload_status IN ('pending', 'validated', 'failed')",
            name="ck_appeal_attachments_status_valid",
        ),
    )
    op.create_index("idx_appeal_attachments_appeal", "appeal_attachments", ["appeal_id"])


def downgrade() -> None:
    """Drop Phase 11 review/appeal tables and document columns cleanly."""
    op.drop_index("idx_appeal_attachments_appeal", table_name="appeal_attachments")
    op.drop_table("appeal_attachments")

    op.drop_index("idx_appeals_ws_status", table_name="appeals")
    op.drop_index("idx_appeals_review", table_name="appeals")
    op.drop_index("uq_appeals_document_open", table_name="appeals")
    op.drop_table("appeals")

    op.drop_index("uq_review_note_templates_ws_title", table_name="review_note_templates")
    op.drop_table("review_note_templates")

    op.drop_index("idx_review_note_revisions_note", table_name="review_note_revisions")
    op.drop_table("review_note_revisions")

    op.drop_index("idx_review_notes_ws", table_name="review_notes")
    op.drop_index("idx_review_notes_doc_vis", table_name="review_notes")
    op.drop_table("review_notes")

    op.drop_index("idx_reviews_ws_reviewer", table_name="reviews")
    op.drop_index("idx_reviews_document_created", table_name="reviews")
    op.drop_table("reviews")

    op.drop_index("idx_documents_assigned_reviewer", table_name="documents")
    op.drop_index("idx_documents_ws_review_queue", table_name="documents")
    op.drop_column("documents", "review_locked_until")
    op.drop_column("documents", "review_locked_by")
    op.drop_column("documents", "assigned_reviewer_id")
