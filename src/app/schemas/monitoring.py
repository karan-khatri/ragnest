from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class QuestionTotals(BaseModel):
    total: int
    failed: int
    # Of answered questions; None when there were none.
    median_ms: int | None
    p95_ms: int | None
    median_first_token_ms: int | None


class StepTiming(BaseModel):
    step: str
    count: int
    median_ms: int
    p95_ms: int


class TimeSlot(BaseModel):
    start: datetime
    answered: int
    failed: int
    llm_tokens: int
    embedding_tokens: int
    rerank_tokens: int


class ModelUsage(BaseModel):
    call_type: str
    provider: str
    model: str
    calls: int
    errors: int
    median_ms: int
    input_tokens: int
    output_tokens: int


class QuestionRunResponse(BaseModel):
    id: str
    created_at: datetime
    intent: str | None
    llm_model: str | None
    total_ms: int
    first_token_ms: int | None
    steps: dict[str, int]
    retrieved: int | None
    cited: int | None
    success: bool
    error_message: str | None


class IndexingRunResponse(BaseModel):
    created_at: datetime
    document: str | None  # None once the record's document no longer exists
    parser: str | None
    chunk_count: int | None
    duration_ms: int
    success: bool
    error_message: str | None


class MonitoringError(BaseModel):
    created_at: datetime
    source: str  # "question" | "model call" | "indexing"
    subject: str | None
    message: str | None


class MonitoringSummary(BaseModel):
    range: str
    since: datetime
    bucket: str  # "hour" | "day"
    questions: QuestionTotals
    steps: list[StepTiming]
    timeline: list[TimeSlot]
    models: list[ModelUsage]
    recent_questions: list[QuestionRunResponse]
    documents_by_status: dict[str, int]
    recent_indexing: list[IndexingRunResponse]
    errors: list[MonitoringError]
    error_count: int
