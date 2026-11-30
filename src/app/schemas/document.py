from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

Parser = Literal["pymupdf", "docling"]


class PresignRequest(BaseModel):
    workspace_id: str
    file_names: list[str]
    parser: Parser = "pymupdf"


class ConversationPresignRequest(BaseModel):
    """No workspace_id: a conversation-scoped upload inherits the conversation's
    workspace rather than letting the client choose it."""

    file_names: list[str]
    parser: Parser = "pymupdf"


class PresignedUpload(BaseModel):
    document_id: str
    file_name: str
    upload_url: str
    upload_fields: dict[str, str]


class DocumentFile(BaseModel):
    """A short-lived link to a document's PDF, for the in-app reader."""

    document_id: str
    file_name: str
    url: str


class DocumentStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    workspace_id: str
    user_id: str
    conversation_id: str | None = None
    original_filename: str
    status: str
    parser: str = "pymupdf"
    error_message: str | None = None
    chunk_count: int | None = None
    # A parsed ZIP has arrived and is waiting for the worker. Worked out from
    # storage when the document is read, not stored.
    parsed_upload_pending: bool = False
    created_at: datetime
    updated_at: datetime
