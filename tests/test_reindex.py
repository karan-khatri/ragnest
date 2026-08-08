from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import app.services.reindex as reindex_module
from app.core.exceptions import ServiceError
from app.services.reindex import get_rebuild_status, start_rebuild_index

pytestmark = pytest.mark.usefixtures("test_db")


def _reset_job() -> None:
    reindex_module._job.update(
        status="idle", total=0, processed=0, failed=0, started_at=None, finished_at=None
    )


def _fake_document(document_id: str) -> MagicMock:
    document = MagicMock()
    document.id = document_id
    document.s3_key = f"uploads/{document_id}/file.pdf"
    return document


async def test_start_rebuild_index_rejects_a_concurrent_start() -> None:
    _reset_job()
    reindex_module._job["status"] = "running"

    with pytest.raises(ServiceError, match="already in progress"):
        await start_rebuild_index()

    _reset_job()


async def test_start_rebuild_index_queues_every_reindexable_document() -> None:
    _reset_job()
    documents = [_fake_document("doc-1"), _fake_document("doc-2")]
    fake_vector_store = MagicMock()
    fake_vector_store.reset_collection = AsyncMock()

    with (
        patch("app.services.reindex.list_reindexable_documents", AsyncMock(return_value=documents)),
        patch("app.services.reindex.get_vector_store", return_value=fake_vector_store),
        patch("app.services.reindex.asyncio.create_task") as fake_create_task,
    ):
        status = await start_rebuild_index()

    assert status["status"] == "running"
    assert status["total"] == 2
    assert status["processed"] == 0
    assert status["started_at"] is not None
    # The whole collection must be wiped before any document is reprocessed
    # (see reset_collection()'s docstring) - not per-document, and not after
    # the background task starts inserting anything.
    fake_vector_store.reset_collection.assert_awaited_once()
    fake_create_task.assert_called_once()
    # The mocked create_task() never actually schedules the coroutine it was
    # given - close it explicitly so pytest doesn't warn about it.
    fake_create_task.call_args.args[0].close()

    _reset_job()


async def test_run_rebuild_isolates_a_single_document_failure() -> None:
    """One document erroring (ingest_document raises, e.g. a dimension
    mismatch that survived the collection reset) doesn't stop the batch -
    the rest still get processed, and the failure is reflected in the job's
    `failed` count, not raised."""
    _reset_job()
    good = _fake_document("doc-good")
    bad = _fake_document("doc-bad")

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = AsyncMock(return_value=b"%PDF-1.4")
    fake_update_status = AsyncMock()

    async def fake_ingest_side_effect(document: MagicMock, pdf_bytes: bytes) -> None:
        if document.id == "doc-bad":
            raise RuntimeError("weaviate is down")

    fake_ingest_document = AsyncMock(side_effect=fake_ingest_side_effect)

    with (
        patch("app.services.reindex.get_storage", return_value=fake_storage),
        patch("app.services.reindex.update_status", fake_update_status),
        patch("app.services.reindex.ingest_document", fake_ingest_document),
    ):
        await reindex_module._run_rebuild([good, bad])

    assert reindex_module._job["status"] == "completed"
    assert reindex_module._job["processed"] == 1
    assert reindex_module._job["failed"] == 1
    assert reindex_module._job["finished_at"] is not None
    fake_ingest_document.assert_any_await(good, b"%PDF-1.4")

    _reset_job()


async def test_run_rebuild_bounds_concurrency() -> None:
    """No more than _MAX_CONCURRENT_REINDEX documents are ever in flight at
    once, even when the batch is larger."""
    _reset_job()
    documents = [_fake_document(f"doc-{i}") for i in range(6)]

    in_flight = 0
    max_observed = 0
    release = asyncio.Event()

    async def fake_get_object_bytes(key: str) -> bytes:
        nonlocal in_flight, max_observed
        in_flight += 1
        max_observed = max(max_observed, in_flight)
        if in_flight >= reindex_module._MAX_CONCURRENT_REINDEX:
            release.set()
        await release.wait()
        in_flight -= 1
        return b"%PDF-1.4"

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = fake_get_object_bytes

    with (
        patch("app.services.reindex.get_storage", return_value=fake_storage),
        patch("app.services.reindex.update_status", AsyncMock()),
        patch("app.services.reindex.ingest_document", AsyncMock()),
    ):
        await reindex_module._run_rebuild(documents)

    assert max_observed <= reindex_module._MAX_CONCURRENT_REINDEX
    assert reindex_module._job["processed"] == 6

    _reset_job()


def test_get_rebuild_status_returns_a_copy_not_the_live_dict() -> None:
    _reset_job()
    status = get_rebuild_status()
    status["status"] = "mutated"

    assert reindex_module._job["status"] == "idle"

    _reset_job()
