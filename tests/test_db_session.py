from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.db.session import bootstrap_lock


def _fake_engine(fake_conn: MagicMock) -> MagicMock:
    """engine.connect() returns an async context manager - build a fake
    engine whose .connect() yields fake_conn, matching bootstrap_lock()'s
    `async with engine.connect() as conn` usage. AsyncEngine.connect is a
    read-only attribute on the real engine, so the whole `engine` name in
    the module has to be replaced, not just the one attribute."""
    fake_ctx = MagicMock()
    fake_ctx.__aenter__ = AsyncMock(return_value=fake_conn)
    fake_ctx.__aexit__ = AsyncMock(return_value=False)
    fake_engine = MagicMock()
    fake_engine.connect = MagicMock(return_value=fake_ctx)
    return fake_engine


async def test_bootstrap_lock_acquires_and_releases_the_advisory_lock() -> None:
    fake_conn = MagicMock()
    fake_conn.execute = AsyncMock()

    with patch("app.db.session.engine", _fake_engine(fake_conn)):
        async with bootstrap_lock():
            pass

    assert fake_conn.execute.await_count == 2
    lock_sql = str(fake_conn.execute.await_args_list[0].args[0])
    unlock_sql = str(fake_conn.execute.await_args_list[1].args[0])
    assert "pg_advisory_lock" in lock_sql
    assert "pg_advisory_unlock" in unlock_sql


async def test_bootstrap_lock_releases_even_if_the_protected_block_raises() -> None:
    fake_conn = MagicMock()
    fake_conn.execute = AsyncMock()

    with patch("app.db.session.engine", _fake_engine(fake_conn)):
        with pytest.raises(RuntimeError, match="boom"):
            async with bootstrap_lock():
                raise RuntimeError("boom")

    # Both the lock and the unlock still ran despite the exception - a crash
    # partway through seeding must never leave the advisory lock held forever.
    assert fake_conn.execute.await_count == 2
