"""User ORM model (extended for v2 RBAC, profile, timezone, and account status)."""

import uuid
from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class User(Base):
    """Registered application user account."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'admin')", name="role_valid"),
        CheckConstraint("system_role IN ('user', 'admin')", name="system_role_valid"),
        CheckConstraint("status IN ('active', 'locked', 'deleted')", name="status_valid"),
        CheckConstraint("week_start IN ('auto', 'monday', 'sunday')", name="week_start_valid"),
        CheckConstraint("week_start IN ('auto', 'monday', 'sunday')", name="week_start_valid"),
        CheckConstraint("daily_token_used >= 0", name="daily_token_used_non_negative"),
        Index("uq_users_email_lower", text("LOWER(email)"), unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, server_default="user")
    system_role: Mapped[str] = mapped_column(String(16), nullable=False, server_default="user")
    display_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    bio: Mapped[str | None] = mapped_column(Text, nullable=True)
    avatar_object_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, server_default="Asia/Ho_Chi_Minh"
    )
    locale: Mapped[str] = mapped_column(String(16), nullable=False, server_default="vi")
    week_start: Mapped[str] = mapped_column(String(16), nullable=False, server_default="auto")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="active")
    notification_prefs: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    daily_token_used: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    daily_token_reset_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
