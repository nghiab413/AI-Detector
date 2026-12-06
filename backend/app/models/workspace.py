"""Workspace and WorkspaceMember ORM models (v2 multi-tenant RBAC foundation)."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Workspace(Base):
    """Multi-tenant submission & review workspace."""

    __tablename__ = "workspaces"
    __table_args__ = (
        CheckConstraint(
            "default_ai_flag_threshold BETWEEN 0 AND 100",
            name="default_ai_flag_threshold_range",
        ),
        CheckConstraint(
            "default_similarity_flag_threshold BETWEEN 0 AND 100",
            name="default_similarity_flag_threshold_range",
        ),
        CheckConstraint("retention_days BETWEEN 7 AND 90", name="retention_days_range"),
        Index("idx_workspaces_created_by", "created_by"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    allow_cross_workspace_matching: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    default_ai_flag_threshold: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="70"
    )
    default_similarity_flag_threshold: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="40"
    )
    retention_days: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="30")
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class WorkspaceMember(Base):
    """Membership binding a user to a workspace with a specific RBAC role."""

    __tablename__ = "workspace_members"
    __table_args__ = (
        CheckConstraint(
            "role IN ('reviewer', 'author', 'member', 'guest')",
            name="role_valid",
        ),
        CheckConstraint(
            "NOT is_owner OR role = 'reviewer'",
            name="owner_must_be_reviewer",
        ),
        UniqueConstraint("workspace_id", "user_id", name="uq_workspace_members_ws_user"),
        Index("idx_workspace_members_user_ws", "user_id", "workspace_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    is_owner: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
