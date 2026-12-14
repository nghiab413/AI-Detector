"""Workspace and WorkspaceMember ORM models (v2 multi-tenant RBAC foundation)."""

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
    UniqueConstraint,
    desc,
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
            "workspace_type IN ('class', 'department', 'team')",
            name="type_valid",
        ),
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
    workspace_type: Mapped[str] = mapped_column(String(24), nullable=False, server_default="team")
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="Asia/Ho_Chi_Minh"
    )
    cover_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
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


class WorkspaceInvite(Base):
    """Email or shareable code invitation with hashed secret and atomic use bounds."""

    __tablename__ = "workspace_invites"
    __table_args__ = (
        CheckConstraint("invite_type IN ('email', 'code')", name="type_valid"),
        CheckConstraint(
            "role IN ('reviewer', 'author', 'member', 'guest')",
            name="role_valid",
        ),
        CheckConstraint("max_uses BETWEEN 1 AND 500", name="max_uses_range"),
        CheckConstraint("use_count >= 0 AND use_count <= max_uses", name="use_count_bounds"),
        Index("idx_workspace_invites_ws_created", "workspace_id", desc("created_at")),
        Index("idx_workspace_invites_ws_type", "workspace_id", "invite_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    invite_type: Mapped[str] = mapped_column(String(16), nullable=False)
    target_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    token_or_code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    code_hint: Mapped[str | None] = mapped_column(String(16), nullable=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
