from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class PresignRequest(BaseModel):
    file_names: list[str]


class PresignedUpload(BaseModel):
    document_id: str
    file_name: str
    upload_url: str
    upload_fields: dict[str, str]


class DocumentStatus(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    original_filename: str
    status: str
    error_message: str | None = None
    chunk_count: int | None = None
    created_at: datetime
    updated_at: datetime
