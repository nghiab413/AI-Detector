"""Explanation chatbot HTTP & SSE routes (each endpoint invokes one ChatController method)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import StreamingResponse

from app.controllers.chat_controller import ChatController
from app.controllers.deps import Permission, get_chat_controller, get_current_user, require
from app.models.user import User
from app.schemas.chat import (
    ChatSessionDetail,
    ChatSessionOut,
    CreateChatSessionRequest,
    SendChatMessageRequest,
)

chat_router = APIRouter(prefix="/chat", tags=["chat"])

CurrentUserDep = Annotated[User, Depends(get_current_user)]
ChatControllerDep = Annotated[ChatController, Depends(get_chat_controller)]


@chat_router.post(
    "/sessions",
    response_model=ChatSessionOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Permission.CHAT_USE))],
)
async def create_chat_session(
    payload: CreateChatSessionRequest,
    current_user: CurrentUserDep,
    controller: ChatControllerDep,
) -> ChatSessionOut:
    """Create a chat session linked to an owned completed analysis."""
    return await controller.create_session(user=current_user, payload=payload)


@chat_router.get(
    "/sessions/{session_id}",
    response_model=ChatSessionDetail,
    dependencies=[Depends(require(Permission.CHAT_USE))],
)
async def get_chat_session(
    session_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: ChatControllerDep,
) -> ChatSessionDetail:
    """Return an owned chat session with its ordered message history (404 on IDOR)."""
    return await controller.get_session(user=current_user, session_id=session_id)


@chat_router.delete(
    "/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.CHAT_USE))],
)
async def delete_chat_session(
    session_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: ChatControllerDep,
) -> Response:
    """Delete an owned chat session and its messages (404 on IDOR)."""
    return await controller.delete_session(user=current_user, session_id=session_id)


@chat_router.post(
    "/sessions/{session_id}/messages",
    dependencies=[Depends(require(Permission.CHAT_USE))],
)
async def send_chat_message(
    session_id: uuid.UUID,
    payload: SendChatMessageRequest,
    request: Request,
    current_user: CurrentUserDep,
    controller: ChatControllerDep,
) -> StreamingResponse:
    """Stream an explanation reply via Server-Sent Events (SSE) for an owned chat session."""
    return await controller.send_message(
        user=current_user,
        session_id=session_id,
        payload=payload,
        request=request,
    )
