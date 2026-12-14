"""ORM models for Folders, Tags, DocumentTags, Documents, and DocumentVersions (Phase 7)."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Folder(Base):
    """Hierarchical workspace folder (bounded depth 0..5, soft-deletable)."""

    __tablename__ = "folders"
    __table_args__ = (
        CheckConstraint("depth BETWEEN 0 AND 5", name="depth_range"),
        Index("idx_folders_ws_parent", "workspace_id", "parent_id"),
        Index(
            "uq_folders_ws_parent_name",
            "workspace_id",
            text("COALESCE(parent_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
            text("LOWER(name)"),
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("folders.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    depth: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Tag(Base):
    """Colored workspace label assignable to documents."""

    __tablename__ = "tags"
    __table_args__ = (
        CheckConstraint(
            "color IN ('indigo', 'teal', 'amber', 'rose', 'emerald', 'sky', 'violet', 'slate')",
            name="color_valid",
        ),
        Index("uq_tags_ws_name_lower", "workspace_id", text("LOWER(name)"), unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(48), nullable=False)
    color: Mapped[str] = mapped_column(String(16), nullable=False, server_default="indigo")
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DocumentTag(Base):
    """Many-to-many join row between documents and tags."""

    __tablename__ = "document_tags"
    __table_args__ = (Index("idx_document_tags_tag_id", "tag_id"),)

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("documents.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )
    tag_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
        nullable=False,
    )


class Document(Base):
    """Logical submission/document container holding versions, folder, status, & soft delete."""

    __tablename__ = "documents"
    __table_args__ = (
        CheckConstraint(
            "submission_status IN ('submitted', 'scanning', 'pending_review', 'flagged', "
            "'approved', 'rejected', 'appealed')",
            name="submission_status_valid",
        ),
        Index(
            "idx_documents_ws_campaign_status",
            "workspace_id",
            "campaign_id",
            "submission_status",
        ),
        Index("idx_documents_ws_owner", "workspace_id", "owner_id"),
        Index("idx_documents_ws_folder", "workspace_id", "folder_id"),
        Index("idx_documents_trash_purge", "deleted_at", "purge_after"),
        Index(
            "idx_documents_ws_review_queue",
            "workspace_id",
            "submission_status",
            "created_at",
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index(
            "idx_documents_assigned_reviewer",
            "workspace_id",
            "assigned_reviewer_id",
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="SET NULL"), nullable=True
    )
    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("folders.id", ondelete="SET NULL"), nullable=True
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey(
            "document_versions.id",
            ondelete="SET NULL",
            use_alter=True,
            name="fk_documents_current_version_id",
        ),
        nullable=True,
    )
    submission_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="submitted"
    )
    is_final: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    is_late: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    has_cross_author_duplicate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    assigned_reviewer_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    review_locked_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    review_locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    purge_after: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class DocumentVersion(Base):
    """Immutable physical file upload version (independent S3 object_key per version)."""

    __tablename__ = "document_versions"
    __table_args__ = (
        CheckConstraint("version_no >= 1", name="version_positive"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("media_kind IN ('image', 'document')", name="media_kind_valid"),
        CheckConstraint(
            "upload_status IN ('pending', 'uploaded', 'validated', 'failed')",
            name="upload_status_valid",
        ),
        CheckConstraint(
            "ai_disclosure_level IS NULL OR ai_disclosure_level IN "
            "('none', 'grammar_only', 'outline_brainstorm', 'assisted_draft', 'co_authored')",
            name="ai_disclosure_level_valid",
        ),
        UniqueConstraint("document_id", "version_no", name="uq_doc_versions_doc_ver"),
        Index("idx_doc_versions_sha256", "sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    object_key: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(128), nullable=False)
    media_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extracted_text_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    word_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    image_phash: Mapped[str | None] = mapped_column(String(16), nullable=True)
    image_dhash: Mapped[str | None] = mapped_column(String(16), nullable=True)
    extracted_meta_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    embedded_image_hashes_json: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    upload_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    validation_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ai_disclosure_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_disclosure_tools: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ai_disclosure_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_disclosed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
