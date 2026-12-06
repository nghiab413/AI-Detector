"""RefreshToken repository — sole SQLAlchemy query boundary for `refresh_tokens`."""

import uuid
from datetime import datetime

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.refresh_token import RefreshToken


class RefreshTokenRepository:
    """Data-access methods for RefreshToken rotation and revocation (never commits)."""

    async def add(self, session: AsyncSession, token: RefreshToken) -> RefreshToken:
        """Insert a new refresh token row into the active transaction."""
        session.add(token)
        await session.flush()
        return token

    async def get_by_hash(self, session: AsyncSession, token_hash: str) -> RefreshToken | None:
        """Fetch a refresh token row by SHA-256 hash."""
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_by_hash_for_update(
        self, session: AsyncSession, token_hash: str
    ) -> RefreshToken | None:
        """Fetch and row-lock a refresh token by SHA-256 hash for atomic rotation."""
        stmt = select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def revoke_family(
        self, session: AsyncSession, *, family_id: uuid.UUID, revoked_at: datetime
    ) -> None:
        """Revoke all active tokens sharing `family_id`."""
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=revoked_at)
        )
        await session.execute(stmt)

    async def revoke_all_for_user(
        self, session: AsyncSession, *, user_id: uuid.UUID, revoked_at: datetime
    ) -> None:
        """Revoke every active refresh token owned by `user_id`."""
        stmt = (
            update(RefreshToken)
            .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
            .values(revoked_at=revoked_at)
        )
        await session.execute(stmt)

    async def revoke_family_for_user(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        family_id: uuid.UUID,
        revoked_at: datetime,
    ) -> int:
        """Revoke an active refresh token family strictly scoped to `user_id`."""
        stmt = (
            update(RefreshToken)
            .where(
                RefreshToken.user_id == user_id,
                RefreshToken.family_id == family_id,
                RefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_at)
            .returning(RefreshToken.id)
        )
        rows = list((await session.execute(stmt)).scalars().all())
        return len(rows)

    async def revoke_other_families_for_user(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        keep_family_id: uuid.UUID | None,
        revoked_at: datetime,
    ) -> int:
        """Revoke all active refresh families of `user_id` except `keep_family_id`."""
        filters = [
            RefreshToken.user_id == user_id,
            RefreshToken.revoked_at.is_(None),
        ]
        if keep_family_id is not None:
            filters.append(RefreshToken.family_id != keep_family_id)
        stmt = (
            update(RefreshToken)
            .where(*filters)
            .values(revoked_at=revoked_at)
            .returning(RefreshToken.id)
        )
        rows = list((await session.execute(stmt)).scalars().all())
        return len(rows)

    async def list_active_sessions_for_user(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        now: datetime,
    ) -> list[RefreshToken]:
        """List non-revoked, unexpired refresh tokens owned by `user_id` newest first."""
        stmt = (
            select(RefreshToken)
            .where(
                RefreshToken.user_id == user_id,
                RefreshToken.revoked_at.is_(None),
                RefreshToken.expires_at > now,
            )
            .order_by(desc(RefreshToken.created_at))
            .limit(100)
        )
        rows = list((await session.execute(stmt)).scalars().all())
        seen_families: set[uuid.UUID] = set()
        unique: list[RefreshToken] = []
        for row in rows:
            if row.family_id not in seen_families:
                seen_families.add(row.family_id)
                unique.append(row)
        return unique
