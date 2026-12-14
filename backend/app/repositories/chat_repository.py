"""ChatSession & ChatMessage repository — sole SQLAlchemy query boundary for chat."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.models.chat import ChatMessage as ChatMessageModel
from app.models.chat import ChatSession
from app.repositories.base import ScopedRepository


class ChatRepository(ScopedRepository):
    """Owner-scoped data-access methods for ChatSession & ChatMessage (never commits)."""

    async def get_session_for_scope(
        self,
        session: AsyncSession,
        *,
        session_id: uuid.UUID,
        scope: AccessScope | None,
        for_update: bool = False,
    ) -> ChatSession | None:
        """Fetch a chat session strictly constrained to mandatory `AccessScope`."""
        checked = self.require_scope(scope)
        return await self.get_session_scoped(
            session, session_id=session_id, owner_id=checked.actor_id, for_update=for_update
        )

    async def get_session_scoped(
        self,
        session: AsyncSession,
        *,
        session_id: uuid.UUID,
        owner_id: uuid.UUID,
        for_update: bool = False,
    ) -> ChatSession | None:
        """Fetch an owned chat session (returns None on IDOR)."""
        stmt = select(ChatSession).where(
            ChatSession.id == session_id,
            ChatSession.owner_id == owner_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def add_session(self, session: AsyncSession, chat_session: ChatSession) -> ChatSession:
        """Insert a new ChatSession row without committing."""
        session.add(chat_session)
        await session.flush()
        return chat_session

    async def delete_session(self, session: AsyncSession, chat_session: ChatSession) -> None:
        """Delete a ChatSession row within the active transaction."""
        await session.delete(chat_session)
        await session.flush()

    async def list_messages_scoped(
        self, session: AsyncSession, *, session_id: uuid.UUID, owner_id: uuid.UUID
    ) -> list[ChatMessageModel]:
        """List ordered chat messages strictly scoped to `owner_id`."""
        stmt = (
            select(ChatMessageModel)
            .where(
                ChatMessageModel.session_id == session_id,
                ChatMessageModel.owner_id == owner_id,
            )
            .order_by(ChatMessageModel.created_at.asc(), ChatMessageModel.id.asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def add_message(
        self, session: AsyncSession, message: ChatMessageModel
    ) -> ChatMessageModel:
        """Insert a new ChatMessage row without committing."""
        session.add(message)
        await session.flush()
        return message
