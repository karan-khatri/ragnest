"""What the Monitoring dashboard shows: how long questions and indexing take,
what they cost in tokens, and what fails.

Model calls are already recorded by services/llm_calls.py. This adds one record
per question (with the time each step took) and per indexing attempt, and
summarises all three. No question or answer text is kept here.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from statistics import median

from sqlalchemy import func, select

from app.core.logging import redact_secrets
from app.db.models import Document, IngestionRun, LLMCall, QuestionRun
from app.db.session import async_session_factory
from app.services.llm_calls import log_in_background, record_llm_call
from app.services.rag_settings import RuntimeRagConfig
from app.services.reranker import RerankerProvider

# The pipeline's steps in the order they run.
STEPS = ("rewrite", "search", "rerank", "web", "context", "generate")
RANGES = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
_RECENT = 20
_CHARS_PER_TOKEN_ESTIMATE = 4
_LOCAL_RERANKERS = {"cross_encoder", "qwen3"}


def _elapsed_ms(since: float) -> int:
    return int((time.perf_counter() - since) * 1000)


def _clean(message: str | None) -> str | None:
    return redact_secrets(message)[:2000] if message else None


@dataclass
class QuestionTimer:
    """Collects one question's measurements while the pipeline runs."""

    conversation_id: str
    workspace_id: str
    intent: str | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    retrieved: int | None = None
    cited: int | None = None
    first_token_ms: int | None = None
    steps: dict[str, int] = field(default_factory=dict)
    _started: float = field(default_factory=time.perf_counter)

    @contextmanager
    def step(self, name: str) -> Iterator[None]:
        """Times a step, including one that raises."""
        start = time.perf_counter()
        try:
            yield
        finally:
            self.steps[name] = self.steps.get(name, 0) + _elapsed_ms(start)

    def token(self) -> None:
        if self.first_token_ms is None:
            self.first_token_ms = _elapsed_ms(self._started)

    def finish(self, error: str | None = None) -> None:
        """Saves the record without delaying, or being able to break, the answer."""
        log_in_background(
            record_question(
                conversation_id=self.conversation_id,
                workspace_id=self.workspace_id,
                intent=self.intent,
                llm_provider=self.llm_provider,
                llm_model=self.llm_model,
                total_ms=_elapsed_ms(self._started),
                first_token_ms=self.first_token_ms,
                steps=dict(self.steps),
                retrieved=self.retrieved,
                cited=self.cited,
                success=error is None,
                error_message=_clean(error),
            ),
            "question run",
        )


async def record_question(**values: object) -> None:
    async with async_session_factory() as session:
        session.add(QuestionRun(**values))
        await session.commit()


async def record_ingestion(document_id: str, duration_ms: int, error: str | None) -> None:
    async with async_session_factory() as session:
        session.add(
            IngestionRun(
                document_id=document_id,
                duration_ms=duration_ms,
                success=error is None,
                error_message=_clean(error),
            )
        )
        await session.commit()


async def timed_rerank(
    reranker: RerankerProvider,
    runtime: RuntimeRagConfig,
    query: str,
    candidates: list[dict[str, object]],
) -> list[dict[str, object]]:
    """Reranks, recording the call like any other model call. Token counts are
    estimated from the text sent; local models cost nothing but still take time."""
    provider, model = runtime.reranker_provider, runtime.reranker_model
    if provider is None or model is None or not candidates:
        return await reranker.rerank(query, candidates)

    characters = sum(len(query) + len(str(item.get("text", ""))) for item in candidates)
    start = time.perf_counter()
    error: str | None = None
    try:
        return await reranker.rerank(query, candidates)
    except Exception as exc:
        error = str(exc)
        raise
    finally:
        log_in_background(
            record_llm_call(
                call_type="rerank",
                provider=provider,
                model=model,
                prompt_text=query,
                response_text=f"<{len(candidates)} passages scored>",
                prompt_tokens=characters // _CHARS_PER_TOKEN_ESTIMATE,
                completion_tokens=None,
                latency_ms=_elapsed_ms(start),
                success=error is None,
                error_message=error,
            ),
            "rerank call",
        )


# --- Summary -----------------------------------------------------------------


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _median(values: list[int]) -> int | None:
    return int(median(values)) if values else None


def _p95(values: list[int]) -> int | None:
    """The time 95% finished within (nearest rank)."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(-(-95 * len(ordered) // 100) - 1, 0)]


def _bucket_starts(now: datetime, range_key: str, offset: timedelta) -> tuple[str, list[datetime]]:
    """The chart's time slots, as UTC instants aligned to the viewer's hours or days."""
    unit = "hour" if range_key == "24h" else "day"
    step = timedelta(hours=1) if unit == "hour" else timedelta(days=1)
    local = (now + offset).replace(minute=0, second=0, microsecond=0)
    if unit == "day":
        local = local.replace(hour=0)
    count = int(RANGES[range_key] / step)
    return unit, [local - offset - step * index for index in reversed(range(count))]


async def summarise(range_key: str, utc_offset_minutes: int = 0, now: datetime | None = None) -> dict:
    """Everything the dashboard shows for the last 24 hours, 7 or 30 days."""
    now = now or datetime.now(UTC)
    offset = timedelta(minutes=utc_offset_minutes)
    unit, starts = _bucket_starts(now, range_key, offset)
    since = starts[0]

    async with async_session_factory() as session:
        questions = list(
            (
                await session.execute(
                    select(QuestionRun)
                    .where(QuestionRun.created_at >= since)
                    .order_by(QuestionRun.created_at.desc())
                )
            ).scalars()
        )
        # Columns only: a call's prompt text can be large.
        calls = (
            await session.execute(
                select(
                    LLMCall.call_type,
                    LLMCall.provider,
                    LLMCall.model,
                    LLMCall.prompt_tokens,
                    LLMCall.completion_tokens,
                    LLMCall.latency_ms,
                    LLMCall.success,
                    LLMCall.error_message,
                    LLMCall.created_at,
                )
                .where(LLMCall.created_at >= since)
                .order_by(LLMCall.created_at.desc())
            )
        ).all()
        # A chat attachment is private to its owner, so its name isn't shown.
        runs = (
            await session.execute(
                select(IngestionRun, Document)
                .outerjoin(Document, Document.id == IngestionRun.document_id)
                .where(IngestionRun.created_at >= since)
                .order_by(IngestionRun.created_at.desc())
            )
        ).all()
        by_status = dict(
            (
                await session.execute(
                    select(Document.status, func.count())
                    .where(Document.deleted_at.is_(None))
                    .group_by(Document.status)
                )
            ).all()
        )

    timeline = [
        {"start": start, "answered": 0, "failed": 0, "llm_tokens": 0, "embedding_tokens": 0, "rerank_tokens": 0}
        for start in starts
    ]

    def slot(created_at: datetime) -> dict:
        created = _utc(created_at)
        index = next((i for i in range(len(starts) - 1, -1, -1) if created >= starts[i]), 0)
        return timeline[index]

    for question in questions:
        slot(question.created_at)["answered" if question.success else "failed"] += 1

    models: dict[tuple[str, str, str], dict] = {}
    for call in calls:
        tokens = (call.prompt_tokens or 0) + (call.completion_tokens or 0)
        slot(call.created_at)[f"{call.call_type}_tokens"] += tokens
        row = models.setdefault(
            (call.call_type, call.provider, call.model),
            {"calls": 0, "errors": 0, "input_tokens": 0, "output_tokens": 0, "times": []},
        )
        row["calls"] += 1
        row["errors"] += 0 if call.success else 1
        row["input_tokens"] += call.prompt_tokens or 0
        row["output_tokens"] += call.completion_tokens or 0
        row["times"].append(call.latency_ms)

    answered = [q for q in questions if q.success]
    steps = []
    for name in STEPS:
        times = [q.steps[name] for q in questions if name in (q.steps or {})]
        if times:
            steps.append({"step": name, "count": len(times), "median_ms": _median(times), "p95_ms": _p95(times)})

    indexing = [
        {
            "created_at": _utc(run.created_at),
            "document": None if document is None
            else ("Chat attachment" if document.conversation_id else document.original_filename),
            "parser": None if document is None else document.parser,
            "chunk_count": None if document is None or not run.success else document.chunk_count,
            "duration_ms": run.duration_ms,
            "success": run.success,
            "error_message": run.error_message,
        }
        for run, document in runs
    ]

    def error(created_at: datetime, source: str, subject: str | None, message: str | None) -> dict:
        return {"created_at": _utc(created_at), "source": source, "subject": subject, "message": message}

    errors = [
        *(error(q.created_at, "question", q.llm_model, q.error_message) for q in questions if not q.success),
        *(
            error(c.created_at, "model call", f"{c.provider} / {c.model}", c.error_message)
            for c in calls if not c.success
        ),
        *(
            error(i["created_at"], "indexing", i["document"], i["error_message"])
            for i in indexing if not i["success"]
        ),
    ]
    errors.sort(key=lambda item: item["created_at"], reverse=True)

    return {
        "range": range_key,
        "since": since,
        "bucket": unit,
        "questions": {
            "total": len(questions),
            "failed": len(questions) - len(answered),
            "median_ms": _median([q.total_ms for q in answered]),
            "p95_ms": _p95([q.total_ms for q in answered]),
            "median_first_token_ms": _median(
                [q.first_token_ms for q in answered if q.first_token_ms is not None]
            ),
        },
        "steps": steps,
        "timeline": timeline,
        "models": sorted(
            (
                {
                    "call_type": call_type, "provider": provider, "model": model,
                    "calls": row["calls"], "errors": row["errors"], "median_ms": _median(row["times"]),
                    "input_tokens": row["input_tokens"], "output_tokens": row["output_tokens"],
                }
                for (call_type, provider, model), row in models.items()
            ),
            key=lambda row: row["calls"],
            reverse=True,
        ),
        "recent_questions": [
            {
                "id": q.id, "created_at": _utc(q.created_at), "intent": q.intent, "llm_model": q.llm_model,
                "total_ms": q.total_ms, "first_token_ms": q.first_token_ms, "steps": q.steps or {},
                "retrieved": q.retrieved, "cited": q.cited, "success": q.success,
                "error_message": q.error_message,
            }
            for q in questions[:_RECENT]
        ],
        "documents_by_status": by_status,
        "recent_indexing": indexing[:_RECENT],
        "errors": errors[:_RECENT],
        "error_count": len(errors),
    }
