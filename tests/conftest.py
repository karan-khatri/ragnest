from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.db.models  # noqa: F401 - registers User/Document with Base.metadata
import app.services.reindex as reindex_module
from app.core.rate_limit import limiter
from app.db.base import Base
from app.services.permissions import seed_rbac_defaults
from app.services.rag_settings import load_runtime_settings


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
        status="idle", total=0, processed=0, failed=0, started_at=None, finished_at=None
    )


@pytest.fixture
async def test_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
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

    # create_workspace()/add_member() look up seeded role ids immediately -
    # the real app does this once via _bootstrap_infra(), tests need it too.
    await seed_rbac_defaults()
    # documents.create_document() reads get_runtime_settings() (the cached
    # module-level singleton) to stamp index_config_id/pipeline_id at
    # creation time - it raises if load_runtime_settings() never ran, so
    # every test using this fixture needs this the same way it needs RBAC
    # seeded, not just the tests that explicitly touch RAG settings.
    await load_runtime_settings()

    yield

    await engine.dispose()
