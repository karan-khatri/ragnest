from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

import app.db.models  # noqa: F401 - registers User/Document with Base.metadata
from app.db.base import Base
from app.services.permissions import seed_rbac_defaults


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

    # create_workspace()/add_member() look up seeded role ids immediately -
    # the real app does this once via _bootstrap_infra(), tests need it too.
    await seed_rbac_defaults()

    yield

    await engine.dispose()
