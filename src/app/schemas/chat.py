from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SendMessageRequest(BaseModel):
    content: str


class CreateConversationRequest(BaseModel):
    workspace_id: str


class UpdateConversationRequest(BaseModel):
    title: str | None = None
    # Whether these were present in the request body (not just their value)
    # matters: sending llm_provider=null explicitly clears the override back
    # to the platform default, vs. omitting it entirely leaves it unchanged -
    # see patch_conversation()'s use of model_fields_set.
    llm_provider: str | None = None
    llm_model: str | None = None


class Citation(BaseModel):
    document: str
    page: int | None
    section: str | None
    score: float
    url: str | None = None  # set for web results; None for document citations
    page_label: str | None = None  # the page number printed in the book, when known
    # Absent on web results and on answers saved before sources could be opened.
    document_id: str | None = None
    passage: str | None = None
    # The number the answer cites this passage by, and whether it did. Absent when
    # the answer cited nothing.
    ref: int | None = None
    cited: bool | None = None


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    role: str
    content: str
    citations: list[Citation] | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    created_at: datetime


class ConversationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    workspace_id: str
    title: str | None
    llm_provider: str | None = None
    llm_model: str | None = None
    created_at: datetime
    updated_at: datetime


class ConversationDetail(ConversationResponse):
    messages: list[MessageResponse]


class LLMModelOption(BaseModel):
    provider: str
    model: str
    label: str
