"""ORM models for Phase 3 Auth v2 tokens, login history, and dynamic system settings."""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    desc,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class EmailVerificationToken(Base):
    """Single-use hashed token for confirming a user's email address."""

    __tablename__ = "email_verification_tokens"
    __table_args__ = (
        Index("idx_email_verif_user_created", "user_id", desc("created_at")),
        Index("idx_email_verif_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PasswordResetToken(Base):
    """Single-use hashed token (TTL 15 minutes) for self-service password reset."""

    __tablename__ = "password_reset_tokens"
    __table_args__ = (
        Index("idx_pw_reset_user_created", "user_id", desc("created_at")),
        Index("idx_pw_reset_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LoginEvent(Base):
    """Privacy-safe authentication activity log (masked email, HMAC ip_hash only)."""

    __tablename__ = "login_events"
    __table_args__ = (
        CheckConstraint("method IN ('password', 'google', 'facebook')", name="method_valid"),
        CheckConstraint("outcome IN ('success', 'failed', 'locked')", name="outcome_valid"),
        Index("idx_login_events_user_created", "user_id", desc("created_at")),
        Index("idx_login_events_created_at", desc("created_at")),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    email_masked: Mapped[str] = mapped_column(String(320), nullable=False)
    method: Mapped[str] = mapped_column(String(24), nullable=False, server_default="password")
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    region_approx: Mapped[str | None] = mapped_column(String(120), nullable=True)
    device_summary: Mapped[str | None] = mapped_column(String(120), nullable=True)
    user_agent_short: Mapped[str | None] = mapped_column(String(160), nullable=True)
    is_new_device: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SystemSetting(Base):
    """Dynamic runtime feature flags & operational limits persisted in PostgreSQL."""

    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value_json: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
