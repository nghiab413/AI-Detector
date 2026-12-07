"""Create pg_trgm, folders, tags, document_tags, documents, and document_versions (Phase 7).

Revision ID: 0008_phase7_documents
Revises: 0007_phase6_campaigns
Create Date: 2026-12-08
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0008_phase7_documents"
down_revision: str | None = "0007_phase6_campaigns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ALLOWED_COLORS = "('indigo', 'teal', 'amber', 'rose', 'emerald', 'sky', 'violet', 'slate')"


def upgrade() -> None:
    """Create Phase 7 document management, folders, tags, versions, and pg_trgm index."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "folders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "parent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("depth", sa.SmallInteger(), server_default="0", nullable=False),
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
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("depth BETWEEN 0 AND 5", name="ck_folders_depth_range"),
    )
    op.create_index("idx_folders_ws_parent", "folders", ["workspace_id", "parent_id"])
    op.execute(
        "CREATE UNIQUE INDEX uq_folders_ws_parent_name ON folders "
        "(workspace_id, COALESCE(parent_id, '00000000-0000-0000-0000-000000000000'::uuid), "
        "LOWER(name)) WHERE deleted_at IS NULL"
    )

    op.create_table(
        "tags",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=48), nullable=False),
        sa.Column("color", sa.String(length=16), server_default="indigo", nullable=False),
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
        sa.CheckConstraint(f"color IN {_ALLOWED_COLORS}", name="ck_tags_color_valid"),
    )
    op.execute("CREATE UNIQUE INDEX uq_tags_ws_name_lower ON tags (workspace_id, LOWER(name))")

    op.create_table(
        "documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "campaign_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("campaigns.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "folder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "owner_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("current_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "submission_status",
            sa.String(length=24),
            server_default="submitted",
            nullable=False,
        ),
        sa.Column("is_final", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("is_late", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "has_cross_author_duplicate",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "deleted_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("purge_after", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "submission_status IN ('submitted', 'scanning', 'pending_review', 'flagged', "
            "'approved', 'rejected', 'appealed')",
            name="ck_documents_submission_status_valid",
        ),
    )
    op.create_index(
        "idx_documents_ws_campaign_status",
        "documents",
        ["workspace_id", "campaign_id", "submission_status"],
    )
    op.create_index("idx_documents_ws_owner", "documents", ["workspace_id", "owner_id"])
    op.create_index("idx_documents_ws_folder", "documents", ["workspace_id", "folder_id"])
    op.create_index("idx_documents_trash_purge", "documents", ["deleted_at", "purge_after"])
    op.execute("CREATE INDEX idx_documents_title_trgm ON documents USING gin (title gin_trgm_ops)")

    op.create_table(
        "document_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.Text(), nullable=False, unique=True),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=False),
        sa.Column("media_kind", sa.String(length=16), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=True),
        sa.Column("extracted_text_key", sa.Text(), nullable=True),
        sa.Column("word_count", sa.Integer(), nullable=True),
        sa.Column("image_phash", sa.String(length=16), nullable=True),
        sa.Column("image_dhash", sa.String(length=16), nullable=True),
        sa.Column("upload_status", sa.String(length=16), server_default="pending", nullable=False),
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
        sa.CheckConstraint("version_no >= 1", name="ck_doc_versions_version_positive"),
        sa.CheckConstraint("size_bytes > 0", name="ck_doc_versions_size_positive"),
        sa.CheckConstraint(
            "media_kind IN ('image', 'document')",
            name="ck_doc_versions_media_kind_valid",
        ),
        sa.CheckConstraint(
            "upload_status IN ('pending', 'uploaded', 'validated', 'failed')",
            name="ck_doc_versions_upload_status_valid",
        ),
        sa.UniqueConstraint("document_id", "version_no", name="uq_doc_versions_doc_ver"),
    )
    op.create_index("idx_doc_versions_sha256", "document_versions", ["sha256"])

    op.create_foreign_key(
        "fk_documents_current_version_id",
        "documents",
        "document_versions",
        ["current_version_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.create_table(
        "document_tags",
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "tag_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tags.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
    )
    op.create_index("idx_document_tags_tag_id", "document_tags", ["tag_id"])


def downgrade() -> None:
    """Drop Phase 7 document tables and pg_trgm indexes cleanly."""
    op.drop_index("idx_document_tags_tag_id", table_name="document_tags")
    op.drop_table("document_tags")
    op.drop_constraint("fk_documents_current_version_id", "documents", type_="foreignkey")
    op.drop_index("idx_doc_versions_sha256", table_name="document_versions")
    op.drop_table("document_versions")
    op.execute("DROP INDEX IF EXISTS idx_documents_title_trgm")
    op.drop_index("idx_documents_trash_purge", table_name="documents")
    op.drop_index("idx_documents_ws_folder", table_name="documents")
    op.drop_index("idx_documents_ws_owner", table_name="documents")
    op.drop_index("idx_documents_ws_campaign_status", table_name="documents")
    op.drop_table("documents")
    op.execute("DROP INDEX IF EXISTS uq_tags_ws_name_lower")
    op.drop_table("tags")
    op.execute("DROP INDEX IF EXISTS uq_folders_ws_parent_name")
    op.drop_index("idx_folders_ws_parent", table_name="folders")
    op.drop_table("folders")
