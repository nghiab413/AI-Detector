"""Uploaded file metadata ORM model."""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    desc,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class FileRecord(Base):
    """User-owned file stored in private RustFS bucket."""

    __tablename__ = "files"
    __table_args__ = (
        CheckConstraint("file_category IN ('image', 'pdf', 'docx')", name="file_category_valid"),
        CheckConstraint("declared_size > 0", name="declared_size_positive"),
        CheckConstraint(
            "actual_size IS NULL OR actual_size > 0", name="actual_size_positive_or_null"
        ),
        CheckConstraint(
            "status IN ('pending', 'uploaded', 'validating', 'ready', 'rejected')",
            name="status_valid",
        ),
        CheckConstraint(
            "ai_disclosure_level IS NULL OR ai_disclosure_level IN "
            "('none', 'grammar_only', 'outline_brainstorm', 'assisted_draft', 'co_authored')",
            name="ai_disclosure_level_valid",
        ),
        Index("idx_files_owner_created", "owner_id", desc("created_at")),
        Index("idx_files_owner_status", "owner_id", "status"),
        Index("idx_files_owner_sha256", "owner_id", "sha256"),
        Index("idx_files_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    object_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    declared_mime: Mapped[str] = mapped_column(String(128), nullable=False)
    detected_mime: Mapped[str | None] = mapped_column(String(128), nullable=True)
    file_category: Mapped[str] = mapped_column(String(16), nullable=False)
    declared_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actual_size: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    etag: Mapped[str | None] = mapped_column(String(128), nullable=True)
    sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    reject_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    extracted_meta: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    ai_disclosure_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    ai_disclosure_tools: Mapped[str | None] = mapped_column(String(200), nullable=True)
    ai_disclosure_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_disclosed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
