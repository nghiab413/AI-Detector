"""User repository — sole SQLAlchemy query boundary for `users`."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User


class UserRepository:
    """Data-access methods for User records (never commits transactions)."""

    async def get_by_id(self, session: AsyncSession, user_id: uuid.UUID) -> User | None:
        """Load a user by primary key."""
        return await session.get(User, user_id)

    async def get_by_email(self, session: AsyncSession, email: str) -> User | None:
        """Load a user by case-insensitive email address."""
        stmt = select(User).where(func.lower(User.email) == email.lower())
        return (await session.execute(stmt)).scalar_one_or_none()

    async def add(self, session: AsyncSession, user: User) -> User:
        """Persist a new User record into the current transaction without committing."""
        session.add(user)
        await session.flush()
        return user

    async def delete(self, session: AsyncSession, user: User) -> None:
        """Delete a User record within the current transaction."""
        await session.delete(user)
        await session.flush()
