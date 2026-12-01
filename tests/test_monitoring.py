"""The records and summary behind the Monitoring dashboard."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from test_admin_endpoints import _promote_to_admin, _register_and_login
from test_rag import _classify_reply, _fake_runtime

import app.services.llm_calls as llm_calls
import app.services.monitoring as monitoring
from app.db.models import IngestionRun, LLMCall, QuestionRun
from app.main import app
from app.services.documents import create_document, update_status
from app.services.rag import _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT, stream_chat_response
from app.workers.pdf_worker import _recorded

pytestmark = pytest.mark.usefixtures("test_db")

NOW = datetime(2026, 11, 30, 15, 20, tzinfo=UTC)


async def _saved(model: type) -> list:
    await asyncio.gather(*llm_calls._background_tasks)
    async with monitoring.async_session_factory() as session:
        return list((await session.execute(select(model))).scalars())


async def _add(*rows: object) -> None:
    async with monitoring.async_session_factory() as session:
        session.add_all(rows)
        await session.commit()


def _question(minutes_ago: int, total_ms: int, success: bool = True, **extra: object) -> QuestionRun:
    values = {
        "conversation_id": "c", "workspace_id": "w", "llm_model": "m", "total_ms": total_ms,
        "first_token_ms": total_ms // 2, "steps": {"search": total_ms // 4, "generate": total_ms // 2},
        "success": success, "error_message": None if success else "boom",
        "created_at": NOW - timedelta(minutes=minutes_ago),
    }
    return QuestionRun(**{**values, **extra})


def _call(call_type: str, minutes_ago: int, success: bool = True, tokens: tuple = (100, 20)) -> LLMCall:
    return LLMCall(
        call_type=call_type, provider="p", model=f"{call_type}-model", prompt_tokens=tokens[0],
        completion_tokens=tokens[1], latency_ms=200, success=success,
        error_message=None if success else "rate limited", prompt_text="secret question",
        created_at=NOW - timedelta(minutes=minutes_ago),
    )


async def _run_question(answer_stream, reranker_provider: str | None = None) -> list:
    async def stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        if messages[0]["content"] == _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT:
            yield _classify_reply("general", "q")
            return
        async for piece in answer_stream():
            yield piece

    chunk = {"id": "1", "document_id": "d", "filename": "a.pdf", "page": 1, "text": "text"}
    store = MagicMock(search=AsyncMock(return_value=[chunk]), bm25_search=AsyncMock(return_value=[]))
    reranker = MagicMock(rerank=AsyncMock(side_effect=lambda query, candidates: candidates))
    runtime = _fake_runtime(
        enable_context_compression=False, reranker_provider=reranker_provider,
        reranker_model="rerank-model" if reranker_provider else None,
    )
    with (
        patch("app.services.rag.get_embeddings",
              return_value=MagicMock(embed_query=AsyncMock(return_value=[0.1]))),
        patch("app.services.rag_retrieval.get_vector_store", return_value=store),
        patch("app.services.rag.get_vector_store", return_value=store),
        patch("app.services.rag.get_reranker", return_value=reranker),
        patch("app.services.rag.get_llm_provider", return_value=MagicMock(stream_generate=stream)),
        patch("app.services.rag.get_runtime_settings", return_value=runtime),
        patch("app.services.rag.get_web_search", return_value=None),
    ):
        return [item async for item in stream_chat_response("workspace-1", "conversation-1", "q", [])]


async def test_an_answered_question_records_its_steps_but_no_text() -> None:
    async def answer() -> AsyncIterator[str]:
        yield "Yes [1]."

    await _run_question(answer, reranker_provider="voyage")

    [run] = await _saved(QuestionRun)
    assert (run.success, run.error_message, run.intent) == (True, None, "general")
    assert (run.retrieved, run.cited) == (1, 1)
    assert set(run.steps) == {"rewrite", "search", "rerank", "context", "generate"}
    assert run.first_token_ms is not None and run.first_token_ms <= run.total_ms
    assert "Yes [1]." not in str(vars(run))
    [rerank] = [call for call in await _saved(LLMCall) if call.call_type == "rerank"]
    assert (rerank.provider, rerank.model, rerank.success) == ("voyage", "rerank-model", True)
    assert rerank.prompt_tokens > 0


async def test_a_failed_question_records_the_error_and_the_step_it_reached() -> None:
    async def answer() -> AsyncIterator[str]:
        raise RuntimeError("model unreachable")
        yield  # pragma: no cover

    with pytest.raises(RuntimeError):
        await _run_question(answer)

    [run] = await _saved(QuestionRun)
    assert run.success is False
    assert "model unreachable" in run.error_message
    assert "generate" in run.steps
    assert [c for c in await _saved(LLMCall) if c.call_type == "rerank"] == []  # no reranker configured


async def test_indexing_attempts_are_recorded_whether_or_not_they_work() -> None:
    async def works() -> None:
        return None

    async def breaks() -> None:
        raise ValueError("No extractable text found in PDF")

    await _recorded("doc-ok", works())
    with pytest.raises(ValueError):
        await _recorded("doc-bad", breaks())

    runs = {run.document_id: run for run in await _saved(IngestionRun)}
    assert (runs["doc-ok"].success, runs["doc-ok"].error_message) == (True, None)
    assert runs["doc-bad"].success is False
    assert "No extractable text" in runs["doc-bad"].error_message


async def test_summary_totals_times_tokens_and_errors_within_the_range() -> None:
    await _add(
        _question(5, 1000), _question(10, 3000), _question(70, 2000),
        _question(20, 500, success=False),
        _question(60 * 30, 99_000),  # older than a day
        _call("llm", 5), _call("embedding", 5, tokens=(40, None)), _call("llm", 8, success=False),
        _call("llm", 60 * 30),
    )
    shared = await create_document("shared.pdf", "u", "w")
    private = await create_document("private.pdf", "u", "w", conversation_id="c")
    await update_status(shared.id, "completed", chunk_count=12)
    await _add(
        IngestionRun(document_id=shared.id, duration_ms=800, success=True, created_at=NOW),
        IngestionRun(document_id=private.id, duration_ms=50, success=False, error_message="bad pdf",
                     created_at=NOW - timedelta(minutes=1)),
    )

    summary = await monitoring.summarise("24h", now=NOW)

    assert summary["questions"] == {
        "total": 4, "failed": 1, "median_ms": 2000, "p95_ms": 3000, "median_first_token_ms": 1000,
    }
    assert [s["step"] for s in summary["steps"]] == ["search", "generate"]  # in pipeline order
    assert len(summary["timeline"]) == 24
    current, previous = summary["timeline"][-1], summary["timeline"][-2]
    assert (current["answered"], current["failed"], current["llm_tokens"], current["embedding_tokens"]) == (
        2, 1, 240, 40,
    )
    assert previous["answered"] == 1
    llm = next(m for m in summary["models"] if m["call_type"] == "llm")
    assert (llm["calls"], llm["errors"], llm["input_tokens"], llm["output_tokens"]) == (2, 1, 200, 40)
    # A chat attachment's name is its owner's business.
    assert [r["document"] for r in summary["recent_indexing"]] == ["shared.pdf", "Chat attachment"]
    assert summary["recent_indexing"][0]["chunk_count"] == 12
    assert summary["documents_by_status"] == {"completed": 1, "pending": 1}
    assert sorted(e["source"] for e in summary["errors"]) == ["indexing", "model call", "question"]
    assert summary["error_count"] == 3
    assert "secret question" not in str(summary)
    assert "private.pdf" not in str(summary)


@pytest.mark.parametrize(("range_key", "slots"), [("7d", 7), ("30d", 30)])
async def test_days_start_at_the_viewers_midnight(range_key: str, slots: int) -> None:
    # 23:30 UTC is already the next day two hours east of Greenwich.
    await _add(_question(0, 100, created_at=NOW.replace(day=29, hour=23, minute=30)))

    utc = await monitoring.summarise(range_key, now=NOW)
    east = await monitoring.summarise(range_key, utc_offset_minutes=120, now=NOW)

    assert len(utc["timeline"]) == slots
    assert [t["answered"] for t in utc["timeline"][-2:]] == [1, 0]
    assert [t["answered"] for t in east["timeline"][-2:]] == [0, 1]
    assert east["timeline"][-1]["start"] == datetime(2026, 11, 29, 22, tzinfo=UTC)


async def test_an_empty_range_has_no_times_to_report() -> None:
    summary = await monitoring.summarise("24h", now=NOW)

    assert summary["questions"]["median_ms"] is None
    assert (summary["steps"], summary["models"], summary["errors"]) == ([], [], [])


def test_the_dashboard_needs_the_pipeline_permission() -> None:
    client = TestClient(app)
    user = {"Authorization": f"Bearer {_register_and_login(client, 'mon-user@example.com')}"}
    admin = {"Authorization": f"Bearer {_register_and_login(client, 'mon-admin@example.com')}"}
    asyncio.run(_promote_to_admin("mon-admin@example.com"))

    assert client.get("/api/v1/admin/monitoring").status_code == 401
    assert client.get("/api/v1/admin/monitoring", headers=user).status_code == 403
    response = client.get("/api/v1/admin/monitoring?range=7d&utc_offset_minutes=60", headers=admin)
    assert response.status_code == 200
    assert len(response.json()["data"]["timeline"]) == 7
    assert client.get("/api/v1/admin/monitoring?range=1y", headers=admin).status_code == 422
