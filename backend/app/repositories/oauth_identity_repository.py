"""OAuthIdentity repository — sole SQLAlchemy boundary for `oauth_identities`."""

import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.oauth_identity import OAuthIdentity


class OAuthIdentityRepository:
    """Data-access methods for external OAuth identities (never commits)."""

    async def list_for_user(
        self, session: AsyncSession, *, user_id: uuid.UUID
    ) -> list[OAuthIdentity]:
        """List all OAuth identities linked to a given user."""
        stmt = (
            select(OAuthIdentity)
            .where(OAuthIdentity.user_id == user_id)
            .order_by(OAuthIdentity.created_at.asc())
        )
        result = await session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_provider_subject(
        self,
        session: AsyncSession,
        *,
        provider: str,
        provider_user_id: str,
    ) -> OAuthIdentity | None:
        """Find linked identity by unique `(provider, provider_user_id)` pair."""
        stmt = select(OAuthIdentity).where(
            OAuthIdentity.provider == provider,
            OAuthIdentity.provider_user_id == provider_user_id,
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_for_user_and_provider(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        provider: str,
    ) -> OAuthIdentity | None:
        """Fetch a specific provider link owned by `user_id`."""
        stmt = select(OAuthIdentity).where(
            OAuthIdentity.user_id == user_id,
            OAuthIdentity.provider == provider,
        )
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def add(self, session: AsyncSession, identity: OAuthIdentity) -> OAuthIdentity:
        """Stage a new OAuth identity link and flush without committing."""
        session.add(identity)
        await session.flush()
        return identity

    async def delete_for_user_and_provider(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        provider: str,
    ) -> int:
        """Remove a provider link owned strictly by `user_id` and return deleted row count."""
        stmt = (
            delete(OAuthIdentity)
            .where(
                OAuthIdentity.user_id == user_id,
                OAuthIdentity.provider == provider,
            )
            .returning(OAuthIdentity.id)
        )
        result = await session.execute(stmt)
        return len(result.all())
