"""Layer 4: Maintenance cleanup repository for expired auth tokens & old webhook deliveries."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import delete, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth_v2 import EmailVerificationToken, PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.sharing_export_api import WebhookDelivery


class CleanupRepository:
    """Purges aged auth tokens and webhook delivery records (never commits)."""

    async def purge_expired_auth_and_webhook_records(
        self,
        session: AsyncSession,
        *,
        token_cutoff: datetime,
        delivery_cutoff: datetime,
    ) -> dict[str, int]:
        verif_res = await session.execute(
            delete(EmailVerificationToken).where(
                or_(
                    EmailVerificationToken.expires_at < token_cutoff,
                    EmailVerificationToken.used_at < token_cutoff,
                )
            )
        )
        reset_res = await session.execute(
            delete(PasswordResetToken).where(
                or_(
                    PasswordResetToken.expires_at < token_cutoff,
                    PasswordResetToken.used_at < token_cutoff,
                )
            )
        )
        refresh_res = await session.execute(
            delete(RefreshToken).where(
                or_(
                    RefreshToken.expires_at < token_cutoff,
                    RefreshToken.revoked_at < token_cutoff,
                )
            )
        )
        delivery_res = await session.execute(
            delete(WebhookDelivery).where(WebhookDelivery.created_at < delivery_cutoff)
        )
        return {
            "email_verification_tokens": int(getattr(verif_res, "rowcount", 0) or 0),
            "password_reset_tokens": int(getattr(reset_res, "rowcount", 0) or 0),
            "refresh_tokens": int(getattr(refresh_res, "rowcount", 0) or 0),
            "webhook_deliveries": int(getattr(delivery_res, "rowcount", 0) or 0),
        }
