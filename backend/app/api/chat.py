"""Explanation chatbot HTTP & SSE streaming router (thin HTTP layer, zero business logic)."""

import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_chat_service, get_current_user, get_db_session_factory
from app.db.session import get_db_session
from app.models.user import User
from app.schemas.chat import (
    ChatSessionDetail,
    ChatSessionOut,
    CreateChatSessionRequest,
    SendChatMessageRequest,
)
from app.services.chat import ChatService

chat_router = APIRouter(prefix="/chat", tags=["chat"])

DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]
ChatServiceDep = Annotated[ChatService, Depends(get_chat_service)]
SessionFactoryDep = Annotated[
    Callable[[], AbstractAsyncContextManager[AsyncSession]],
    Depends(get_db_session_factory),
]

_SSE_HEADERS = {
    "Cache-Control": "no-cache, no-transform",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@chat_router.post(
    "/sessions",
    response_model=ChatSessionOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_chat_session(
    payload: CreateChatSessionRequest,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    chat_service: ChatServiceDep,
) -> ChatSessionOut:
    """Create a chat session linked to an owned completed analysis."""
    return await chat_service.create_session(session, user=current_user, payload=payload)


@chat_router.get("/sessions/{session_id}", response_model=ChatSessionDetail)
async def get_chat_session(
    session_id: uuid.UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    chat_service: ChatServiceDep,
) -> ChatSessionDetail:
    """Return an owned chat session with its ordered message history (404 on IDOR)."""
    return await chat_service.get_session(session, user=current_user, session_id=session_id)


@chat_router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chat_session(
    session_id: uuid.UUID,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    chat_service: ChatServiceDep,
) -> Response:
    """Delete an owned chat session and its messages (404 on IDOR)."""
    await chat_service.delete_session(session, user=current_user, session_id=session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@chat_router.post("/sessions/{session_id}/messages")
async def send_chat_message(
    session_id: uuid.UUID,
    payload: SendChatMessageRequest,
    request: Request,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    chat_service: ChatServiceDep,
    session_factory: SessionFactoryDep,
) -> StreamingResponse:
    """Stream an explanation reply via Server-Sent Events (SSE) for an owned chat session."""
    prepared = await chat_service.prepare_message_stream(
        session, user=current_user, session_id=session_id, payload=payload
    )
    return StreamingResponse(
        chat_service.stream_assistant_reply(
            prepared, request=request, session_factory=session_factory
        ),
        media_type="text/event-stream; charset=utf-8",
        headers=_SSE_HEADERS,
    )
