"""Campaign and Notification ORM models (Phase 6)."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    desc,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Campaign(Base):
    """Submission collection campaign within a workspace (with optimistic lock version)."""

    __tablename__ = "campaigns"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'open', 'closed', 'archived')",
            name="status_valid",
        ),
        CheckConstraint("start_at <= deadline AND deadline <= end_at", name="time_order"),
        CheckConstraint("max_file_size_mb BETWEEN 1 AND 100", name="max_file_size_mb_range"),
        CheckConstraint("max_files_per_submission BETWEEN 1 AND 20", name="max_files_range"),
        CheckConstraint("max_resubmissions BETWEEN 0 AND 50", name="max_resubmissions_range"),
        CheckConstraint("ai_flag_threshold BETWEEN 0 AND 100", name="ai_threshold_range"),
        CheckConstraint(
            "similarity_flag_threshold BETWEEN 0 AND 100",
            name="similarity_threshold_range",
        ),
        CheckConstraint("appeal_window_days IN (0, 7, 14)", name="appeal_window_valid"),
        CheckConstraint(
            "color IN ('indigo', 'teal', 'amber', 'rose', 'emerald', 'sky', 'violet', 'slate')",
            name="color_valid",
        ),
        CheckConstraint("version >= 1", name="version_positive"),
        Index("idx_campaigns_ws_status_start", "workspace_id", "status", "start_at"),
        Index("idx_campaigns_ws_deadline", "workspace_id", "deadline"),
        Index("idx_campaigns_ws_end", "workspace_id", "end_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="draft")
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deadline: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    allow_late_submission: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    allowed_mime_types: Mapped[list[str]] = mapped_column(ARRAY(Text()), nullable=False)
    max_file_size_mb: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="20")
    max_files_per_submission: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="5"
    )
    allow_resubmission: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    max_resubmissions: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="3")
    auto_scan: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    require_ai_disclosure: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    blind_grading: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    ai_flag_threshold: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="70"
    )
    similarity_flag_threshold: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="40"
    )
    similarity_exclude_quotes: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    similarity_exclude_references: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    similarity_author_visible: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="true"
    )
    appeal_window_days: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="7"
    )
    color: Mapped[str] = mapped_column(String(24), nullable=False, server_default="indigo")
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class Notification(Base):
    """Per-user in-app notification row with optional deduplication key."""

    __tablename__ = "notifications"
    __table_args__ = (
        Index("idx_notifications_user_read_created", "user_id", "read_at", desc("created_at")),
        Index(
            "uq_notifications_user_dedupe",
            "user_id",
            "dedupe_key",
            unique=True,
            postgresql_where=text("dedupe_key IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    link_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    metadata_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    dedupe_key: Mapped[str | None] = mapped_column(String(160), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    digested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
