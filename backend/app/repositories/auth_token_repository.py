"""Repositories for single-use email verification and password reset tokens (never commits)."""

import uuid
from datetime import datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth_v2 import EmailVerificationToken, PasswordResetToken


class AuthTokenRepository:
    """Atomic data-access boundary for verification and password-reset tokens."""

    async def create_email_verification_token(
        self, session: AsyncSession, record: EmailVerificationToken
    ) -> EmailVerificationToken:
        """Persist a new hashed email verification token into the active transaction."""
        session.add(record)
        await session.flush()
        return record

    async def invalidate_unused_email_verification_tokens(
        self, session: AsyncSession, *, user_id: uuid.UUID, now: datetime
    ) -> None:
        """Mark prior unused verification tokens for `user_id` as superseded."""
        stmt = (
            update(EmailVerificationToken)
            .where(
                EmailVerificationToken.user_id == user_id,
                EmailVerificationToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        await session.execute(stmt)

    async def consume_email_verification_token_atomic(
        self, session: AsyncSession, *, token_hash: str, now: datetime
    ) -> EmailVerificationToken | None:
        """Atomically consume a valid, unexpired, unused email verification token."""
        stmt = (
            update(EmailVerificationToken)
            .where(
                EmailVerificationToken.token_hash == token_hash,
                EmailVerificationToken.used_at.is_(None),
                EmailVerificationToken.expires_at > now,
            )
            .values(used_at=now)
            .returning(EmailVerificationToken)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    async def create_password_reset_token(
        self, session: AsyncSession, record: PasswordResetToken
    ) -> PasswordResetToken:
        """Persist a new hashed password-reset token into the active transaction."""
        session.add(record)
        await session.flush()
        return record

    async def invalidate_unused_password_reset_tokens(
        self, session: AsyncSession, *, user_id: uuid.UUID, now: datetime
    ) -> None:
        """Mark prior unused password-reset tokens for `user_id` as superseded."""
        stmt = (
            update(PasswordResetToken)
            .where(
                PasswordResetToken.user_id == user_id,
                PasswordResetToken.used_at.is_(None),
            )
            .values(used_at=now)
        )
        await session.execute(stmt)

    async def consume_password_reset_token_atomic(
        self, session: AsyncSession, *, token_hash: str, now: datetime
    ) -> PasswordResetToken | None:
        """Atomically consume a valid, unexpired, unused password-reset token."""
        stmt = (
            update(PasswordResetToken)
            .where(
                PasswordResetToken.token_hash == token_hash,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.expires_at > now,
            )
            .values(used_at=now)
            .returning(PasswordResetToken)
        )
        return (await session.execute(stmt)).scalar_one_or_none()
