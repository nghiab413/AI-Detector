"""Scheduled maintenance cleanup for expired auth tokens and old webhook deliveries (Phase 14)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repositories.cleanup_repository import CleanupRepository

logger = structlog.get_logger(__name__)

_TOKEN_GRACE_DAYS = 7
_WEBHOOK_DELIVERY_RETENTION_DAYS = 30


async def run_auth_and_webhook_cleanup(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
    token_grace_days: int = _TOKEN_GRACE_DAYS,
    webhook_retention_days: int = _WEBHOOK_DELIVERY_RETENTION_DAYS,
) -> dict[str, int]:
    """Delete expired/used auth tokens and aged webhook delivery logs in one transaction."""
    ref_now = now or datetime.now(UTC)
    token_cutoff = ref_now - timedelta(days=token_grace_days)
    delivery_cutoff = ref_now - timedelta(days=webhook_retention_days)
    repo = CleanupRepository()

    async with session_factory() as session:
        counts = await repo.purge_expired_auth_and_webhook_records(
            session,
            token_cutoff=token_cutoff,
            delivery_cutoff=delivery_cutoff,
        )
        await session.commit()

    logger.info("auth_webhook_cleanup_completed", **counts)
    return counts
