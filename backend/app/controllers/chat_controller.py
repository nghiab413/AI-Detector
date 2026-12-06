"""Chatbot controller owning transaction boundaries and FastAPI SSE StreamingResponse."""

import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager

from fastapi import Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.schemas.chat import (
    ChatSessionDetail,
    ChatSessionOut,
    CreateChatSessionRequest,
    SendChatMessageRequest,
)
from app.services.chat import ChatService

_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


class ChatController:
    """Orchestrates ChatService calls, transactions, and SSE streaming response."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        service: ChatService,
        session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]],
    ) -> None:
        self._session = session
        self._service = service
        self._session_factory = session_factory

    async def create_session(
        self, *, user: User, payload: CreateChatSessionRequest
    ) -> ChatSessionOut:
        """Create a chat session and commit transaction."""
        try:
            chat_session = await self._service.create_session(
                self._session, user=user, payload=payload
            )
            await self._session.commit()
            await self._session.refresh(chat_session)
            return ChatSessionOut.model_validate(chat_session)
        except Exception:
            await self._session.rollback()
            raise

    async def get_session(self, *, user: User, session_id: uuid.UUID) -> ChatSessionDetail:
        """Fetch an owned chat session and its message history."""
        return await self._service.get_session(self._session, user=user, session_id=session_id)

    async def delete_session(self, *, user: User, session_id: uuid.UUID) -> Response:
        """Delete an owned chat session and commit transaction."""
        try:
            await self._service.delete_session(self._session, user=user, session_id=session_id)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    async def send_message(
        self,
        *,
        user: User,
        session_id: uuid.UUID,
        payload: SendChatMessageRequest,
        request: Request,
    ) -> StreamingResponse:
        """Persist user message, commit, and stream assistant SSE reply."""
        prepared = await self._service.prepare_message_stream(
            self._session, user=user, session_id=session_id, payload=payload
        )
        try:
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            await self._service.release_stream_slot(prepared.owner_id)
            raise

        return StreamingResponse(
            self._service.stream_assistant_reply(
                prepared,
                is_disconnected=request.is_disconnected,
                session_factory=self._session_factory,
            ),
            media_type="text/event-stream; charset=utf-8",
            headers=_SSE_HEADERS,
        )
