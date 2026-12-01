from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

# Tests must never reach the services a developer is running: one that forgot a
# mock used to drop the real Weaviate collection. Set before anything under app/
# is imported (settings are cached on first use); environment variables win over
# .env. Port 1 refuses connections, so a missing mock fails loudly instead.
os.environ.update(
    DATABASE_URL="postgresql+asyncpg://test:test@127.0.0.1:1/ragnest_test",
    AWS_ENDPOINT_URL="http://127.0.0.1:1",
    AWS_PUBLIC_ENDPOINT_URL="http://127.0.0.1:1",
    S3_BUCKET_NAME="ragnest-test-files",
    SQS_QUEUE_NAME="ragnest-test-events",
    WEAVIATE_URL="http://127.0.0.1:1",
    WEAVIATE_GRPC_PORT="1",
    WEAVIATE_COLLECTION_NAME="TestOnlyChunk",
    OLLAMA_BASE_URL="http://127.0.0.1:1",
    # The default, whatever a developer's .env turns on.
    LLM_CALL_CAPTURE_TEXT="false",
)

import app.db.models  # noqa: F401, E402 - registers User/Document with Base.metadata
import app.services.llm_calls as llm_calls_module  # noqa: E402
import app.services.reindex as reindex_module  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.services.permissions import seed_rbac_defaults  # noqa: E402
from app.services.rag_settings import (  # noqa: E402
    create_model_provider,
    load_runtime_settings,
    update_runtime_settings,
)


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> None:
    """The limiter is a module-level singleton (see core/rate_limit.py) keyed
    by client IP - every test using TestClient shares the same fixed
    "testclient" IP, so without a reset, unrelated tests hitting
    /auth/login or /auth/register would exhaust each other's quota."""
    limiter.reset()


@pytest.fixture(autouse=True)
def _reset_reindex_job() -> None:
    """services.reindex._job is a module-level singleton tracking the
    current/last rebuild-index run - reset it so a "running"/"completed"
    state from one test can't leak into another's assertions."""
    reindex_module._job.update(
        status="idle", total=0, processed=0, failed=0, message=None, started_at=None, finished_at=None
    )


async def _configure_test_pipeline() -> None:
    """The app preseeds no providers, so tests that need a working pipeline
    register their own, the same way an admin would."""
    ids: dict[str, str] = {}
    for kind, provider, model_name in (
        ("llm", "ollama", "llama3.2"),
        ("embedding", "ollama", "mxbai-embed-large"),
        ("embedding", "sentence_transformers", "BAAI/bge-base-en-v1.5"),
        ("reranker", "cross_encoder", "cross-encoder/ms-marco-MiniLM-L-6-v2"),
    ):
        row = await create_model_provider(kind=kind, provider=provider, model_name=model_name)
        ids.setdefault(kind, row.id)
    await update_runtime_settings(
        "test-seed",
        llm_provider_id=ids["llm"],
        embedding_provider_id=ids["embedding"],
        reranker_provider_id=ids["reranker"],
    )


@pytest.fixture(autouse=True)
async def _finish_background_writes() -> AsyncIterator[None]:
    """Monitoring writes are fire-and-forget; let each test's own finish on its
    own event loop. Without a test database they fail, which is logged only."""
    yield
    pending = [task for task in llm_calls_module._background_tasks if not task.done()]
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)


@pytest.fixture
async def empty_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """A fresh install: RBAC seeded, no model providers, no pipeline."""
    db_path = tmp_path / "test.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    monkeypatch.setattr("app.services.users.async_session_factory", session_factory)
    monkeypatch.setattr("app.services.documents.async_session_factory", session_factory)
    monkeypatch.setattr("app.services.conversations.async_session_factory", session_factory)
    monkeypatch.setattr("app.services.workspaces.async_session_factory", session_factory)
    monkeypatch.setattr("app.services.rag_settings.async_session_factory", session_factory)
    monkeypatch.setattr("app.services.permissions.async_session_factory", session_factory)
    monkeypatch.setattr("app.services.refresh_tokens.async_session_factory", session_factory)
    monkeypatch.setattr("app.services.llm_calls.async_session_factory", session_factory)
    monkeypatch.setattr("app.services.monitoring.async_session_factory", session_factory)

    # create_workspace()/add_member() look up seeded role ids immediately -
    # the real app does this once via _bootstrap_infra(), tests need it too.
    await seed_rbac_defaults()
    # Resets the cached module-level runtime config, which would otherwise
    # leak in from whichever test ran before this one.
    await load_runtime_settings()

    yield

    # LoggingLLMProvider/LoggingEmbeddingProvider log fire-and-forget via
    # asyncio.create_task() - in production that's fine (the event loop
    # outlives every request), but pytest-asyncio tears down a fresh loop
    # per test, so any write still in flight when this fixture's engine
    # disposes races the loop closing: the write's aiosqlite worker thread
    # then tries to call back into an already-closed loop, surfacing as a
    # bewildering "Event loop is closed" failure on some *later*,
    # unrelated test. Draining every pending task here, before dispose,
    # keeps each test's writes confined to its own still-open loop.
    pending = [task for task in llm_calls_module._background_tasks if not task.done()]
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)

    await engine.dispose()


@pytest.fixture
def capture_model_text(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stores prompts and responses in llm_calls, which is off by default."""
    monkeypatch.setattr(get_settings(), "llm_call_capture_text", True)


@pytest.fixture
async def test_db(empty_db: None) -> None:
    """empty_db plus a configured pipeline - documents.create_document() and
    every provider factory need one."""
    await _configure_test_pipeline()
