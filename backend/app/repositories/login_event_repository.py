"""LoginEvent repository — owner-scoped query boundary for `login_events`."""

import uuid
from datetime import datetime

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth_v2 import LoginEvent


class LoginEventRepository:
    """Data-access boundary for authentication events (strictly owner-scoped, never commits)."""

    async def add(self, session: AsyncSession, event: LoginEvent) -> LoginEvent:
        """Insert a login event row into the current transaction."""
        session.add(event)
        await session.flush()
        return event

    async def has_prior_success(self, session: AsyncSession, *, user_id: uuid.UUID) -> bool:
        """Return True if the user already has at least one recorded successful login."""
        stmt = (
            select(LoginEvent.id)
            .where(LoginEvent.user_id == user_id, LoginEvent.outcome == "success")
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    async def has_known_device(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        device_summary: str | None,
        ip_hash: str | None,
    ) -> bool:
        """Return True if user already logged in successfully from same device/IP fingerprint."""
        stmt = select(LoginEvent.id).where(
            LoginEvent.user_id == user_id,
            LoginEvent.outcome == "success",
        )
        if device_summary and ip_hash:
            stmt = stmt.where(
                (LoginEvent.device_summary == device_summary) & (LoginEvent.ip_hash == ip_hash)
            )
        elif device_summary:
            stmt = stmt.where(LoginEvent.device_summary == device_summary)
        elif ip_hash:
            stmt = stmt.where(LoginEvent.ip_hash == ip_hash)
        return (await session.execute(stmt.limit(1))).scalar_one_or_none() is not None

    async def list_scoped(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        method: str | None = None,
        outcome: str | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[LoginEvent], int]:
        """List paginated login events strictly owned by `user_id`."""
        filters = [LoginEvent.user_id == user_id]
        if method is not None:
            filters.append(LoginEvent.method == method)
        if outcome is not None:
            filters.append(LoginEvent.outcome == outcome)

        count_stmt = select(func.count(LoginEvent.id)).where(*filters)
        total = int((await session.execute(count_stmt)).scalar_one() or 0)

        rows_stmt = (
            select(LoginEvent)
            .where(*filters)
            .order_by(desc(LoginEvent.created_at), desc(LoginEvent.id))
            .limit(limit)
            .offset(offset)
        )
        rows = list((await session.execute(rows_stmt)).scalars().all())
        return rows, total

    async def list_since_scoped(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        since: datetime,
    ) -> list[LoginEvent]:
        """Load recent login events strictly owned by `user_id` for 30-day analytics."""
        stmt = (
            select(LoginEvent)
            .where(LoginEvent.user_id == user_id, LoginEvent.created_at >= since)
            .order_by(desc(LoginEvent.created_at))
            .limit(2000)
        )
        return list((await session.execute(stmt)).scalars().all())
