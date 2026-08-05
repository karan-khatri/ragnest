from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SendMessageRequest(BaseModel):
    content: str


class CreateConversationRequest(BaseModel):
    workspace_id: str


class UpdateConversationRequest(BaseModel):
    title: str | None = None


class Citation(BaseModel):
    document: str
    page: int | None
    section: str | None
    score: float


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    content: str
    citations: list[Citation] | None = None
    created_at: datetime


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    workspace_id: str
    title: str | None
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationResponse):
    messages: list[MessageResponse]
