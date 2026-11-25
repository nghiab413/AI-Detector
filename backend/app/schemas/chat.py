"""Chatbot session and message Pydantic v2 schemas."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CreateChatSessionRequest(BaseModel):
    """Request schema to open a chat session for an existing analysis."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    analysis_id: uuid.UUID
    title: str | None = Field(default=None, min_length=1, max_length=120)


class SendChatMessageRequest(BaseModel):
    """Request schema to send a user question to the explanation chatbot."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=2000)

    @field_validator("content", mode="after")
    @classmethod
    def reject_null_byte(cls, value: str) -> str:
        """Reject null bytes in chat messages."""
        if "\x00" in value:
            raise ValueError("Tin nhắn không được chứa ký tự null.")
        return value


class ChatSessionOut(BaseModel):
    """Public chat session DTO."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    analysis_id: uuid.UUID
    title: str
    message_count: int
    created_at: datetime
    updated_at: datetime


class ChatMessageOut(BaseModel):
    """Public chat message DTO."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    truncated: bool
    created_at: datetime


class ChatSessionDetail(ChatSessionOut):
    """Chat session metadata together with its ordered message history."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    messages: list[ChatMessageOut] = Field(default_factory=list)
