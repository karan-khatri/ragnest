from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import app.services.reindex as reindex_module
from app.core.exceptions import ServiceError
from app.services import index_lock
from app.services.chunking.base import Chunk
from app.services.embeddings import EmbeddingError
from app.services.reindex import get_rebuild_status, start_rebuild_index
from app.services.storage import ObjectMissingError

pytestmark = pytest.mark.usefixtures("test_db")


def _document(document_id: str, parser: str = "pymupdf") -> MagicMock:
    document = MagicMock()
    document.id = document_id
    document.parser = parser
    document.deleted_at = None
    document.s3_key = f"uploads/{document_id}/file.pdf"
    document.original_filename = f"{document_id}.pdf"
    return document


def _stored(*texts: str, vector: list[float] | None = None, section: str | None = None) -> list[dict]:
    chunks = []
    for index, text in enumerate(texts):
        chunk = {
            "text": text, "chunk_index": index, "page": index + 1, "section": section,
            "page_label": str(index + 1), "parent_key": "s0001",
        }
        if vector is not None:
            chunk["vector"] = vector
        chunks.append(chunk)
    return chunks


class _Rig:
    """The rebuild's collaborators, faked."""

    def __init__(self, documents: list[MagicMock], stored: dict[str, list[dict]]) -> None:
        self.store = MagicMock()
        self.store.create_rebuild_collection = AsyncMock(return_value="Chunk_new")
        self.store.activate_collection = AsyncMock()
        self.store.discard_collection = AsyncMock()
        self.store.upsert_chunks = AsyncMock()
        self.store.delete_chunks_for_document = AsyncMock()
        self.store.fetch_all_chunks = AsyncMock(
            side_effect=lambda document_id, include_vector=False: stored.get(document_id, [])
        )
        self.documents = documents
        self.storage = MagicMock()
        self.storage.get_object_bytes = AsyncMock(return_value=b"%PDF-1.4")
        # The "current model" gives every text this vector.
        self.model_vector = [0.0, 1.0]
        self.embedder = MagicMock()
        self.embedder.embed_documents = AsyncMock(side_effect=lambda texts: [self.model_vector for _ in texts])
        self.embedder.embed = AsyncMock(side_effect=lambda text: self.model_vector)
        self.build_standard = AsyncMock(return_value=[Chunk(text="rechunked", page=1)])
        self.build_parsed = AsyncMock(return_value=[Chunk(text="from zip", page=1)])
        self.mark_indexed = AsyncMock()
        self.update_status = AsyncMock()

    @contextmanager
    def active(self) -> Iterator[None]:
        by_id = {document.id: document for document in self.documents}
        with (
            patch("app.services.reindex.get_vector_store", return_value=self.store),
            patch("app.services.ingestion.get_vector_store", return_value=self.store),
            patch("app.services.reindex.get_storage", return_value=self.storage),
            patch("app.services.reindex.get_embeddings", AsyncMock(return_value=self.embedder)),
            patch("app.services.ingestion.get_embeddings", AsyncMock(return_value=self.embedder)),
            patch("app.services.reindex.list_reindexable_documents", AsyncMock(return_value=self.documents)),
            patch("app.services.reindex.get_document", AsyncMock(side_effect=by_id.get)),
            patch("app.services.reindex.build_standard_chunks", self.build_standard),
            patch("app.services.reindex.build_parsed_chunks", self.build_parsed),
            patch("app.services.reindex.mark_indexed", self.mark_indexed),
            patch("app.services.reindex.update_status", self.update_status),
        ):
            yield

    async def run(self) -> None:
        reindex_module._job["status"] = "running"
        with self.active():
            await reindex_module._run_rebuild()

    def written(self, document_id: str) -> tuple[list[str], list[list[float]], dict]:
        for call in self.store.upsert_chunks.await_args_list:
            if call.args[0] == document_id:
                return call.args[5], call.args[6], call.kwargs
        raise AssertionError(f"nothing was written for {document_id}")


async def test_start_rebuild_index_rejects_a_concurrent_start() -> None:
    reindex_module._job["status"] = "running"

    with pytest.raises(ServiceError, match="already in progress"):
        await start_rebuild_index()


async def test_start_rebuild_index_touches_nothing_before_the_job_runs() -> None:
    rig = _Rig([_document("doc-1"), _document("doc-2")], {})

    with rig.active(), patch("app.services.reindex._run_rebuild", AsyncMock()) as job:
        status = await start_rebuild_index()
        await asyncio.sleep(0)

    assert status["status"] == "running"
    assert status["total"] == 2
    assert status["started_at"] is not None
    job.assert_awaited_once()
    assert rig.store.method_calls == []


async def test_standard_documents_are_rechunked_into_a_new_collection_then_switched_to() -> None:
    rig = _Rig([_document("std")], {"std": _stored("old chunk")})

    await rig.run()

    texts, vectors, kwargs = rig.written("std")
    assert (texts, vectors) == (["rechunked"], [[0.0, 1.0]])
    assert kwargs["collection_name"] == "Chunk_new"
    rig.store.activate_collection.assert_awaited_once_with("Chunk_new")
    rig.mark_indexed.assert_awaited_once_with("std", 1)
    assert get_rebuild_status()["status"] == "completed"
    assert get_rebuild_status()["processed"] == 1


async def test_docling_chunks_are_copied_unchanged_when_the_embedding_model_is_the_same() -> None:
    stored = _stored("alpha", "beta", vector=[0.0, 1.0], section="Setup")
    rig = _Rig([_document("dl", "docling")], {"dl": stored})

    await rig.run()

    texts, vectors, kwargs = rig.written("dl")
    assert texts == ["alpha", "beta"]
    assert vectors == [[0.0, 1.0], [0.0, 1.0]]
    assert kwargs["parent_keys"] == ["s0001", "s0001"]
    assert kwargs["page_labels"] == ["1", "2"]
    # One probe to recognise the model - the rest is not paid for again.
    rig.embedder.embed_documents.assert_awaited_once_with(["Setup\n\nalpha"])
    rig.build_parsed.assert_not_awaited()
    rig.storage.get_object_bytes.assert_not_awaited()
    rig.store.activate_collection.assert_awaited_once()


@pytest.mark.parametrize("old_vector", [[1.0, 0.0], [0.1, 0.2, 0.3]])
async def test_docling_chunks_are_reembedded_not_rechunked_when_the_model_changed(
    old_vector: list[float],
) -> None:
    stored = _stored("alpha", "beta", vector=old_vector, section="Setup")
    rig = _Rig([_document("dl", "docling")], {"dl": stored})

    await rig.run()

    texts, vectors, _ = rig.written("dl")
    assert texts == ["alpha", "beta"]
    assert vectors == [[0.0, 1.0], [0.0, 1.0]]
    # Embedded the same way ingestion did it: section path, then text.
    assert rig.embedder.embed_documents.await_args.args[0] == ["Setup\n\nalpha", "Setup\n\nbeta"]
    rig.build_parsed.assert_not_awaited()
    rig.build_standard.assert_not_awaited()


async def test_a_docling_document_with_nothing_indexed_is_built_from_its_uploads() -> None:
    rig = _Rig([_document("dl", "docling")], {})

    await rig.run()

    assert rig.written("dl")[0] == ["from zip"]
    rig.build_parsed.assert_awaited_once()


async def test_one_failure_keeps_the_old_index_and_leaves_every_status_alone() -> None:
    rig = _Rig([_document("good"), _document("bad")], {"good": _stored("a"), "bad": _stored("b")})

    async def build(pdf_bytes: bytes) -> list[Chunk]:
        return [Chunk(text="rechunked", page=1)]

    rig.build_standard.side_effect = [await build(b""), RuntimeError("weaviate is down")]

    await rig.run()

    rig.store.activate_collection.assert_not_awaited()
    rig.store.discard_collection.assert_awaited_once_with("Chunk_new")
    rig.mark_indexed.assert_not_awaited()
    rig.update_status.assert_not_awaited()
    status = get_rebuild_status()
    assert status["status"] == "failed"
    assert "previous index was kept" in str(status["message"])
    assert (status["processed"], status["failed"]) == (1, 1)


async def test_an_embedding_outage_never_switches_to_a_partial_index() -> None:
    rig = _Rig([_document("std")], {"std": _stored("a")})
    rig.embedder.embed_documents.side_effect = EmbeddingError("429 rate limited")
    rig.embedder.embed.side_effect = EmbeddingError("429 rate limited")

    await rig.run()

    rig.store.activate_collection.assert_not_awaited()
    assert get_rebuild_status()["status"] == "failed"


async def test_a_missing_pdf_falls_back_to_the_stored_chunks() -> None:
    rig = _Rig([_document("std")], {"std": _stored("kept one", "kept two")})
    rig.storage.get_object_bytes.side_effect = ObjectMissingError("gone")

    await rig.run()

    assert rig.written("std")[0] == ["kept one", "kept two"]
    rig.build_standard.assert_not_awaited()
    rig.store.activate_collection.assert_awaited_once()


async def test_a_document_with_nothing_left_is_marked_failed_without_blocking_the_rest() -> None:
    gone, fine = _document("gone", "docling"), _document("fine")
    rig = _Rig([gone, fine], {"fine": _stored("a")})

    async def get_bytes(key: str) -> bytes:
        if "gone" in key:
            raise ObjectMissingError(key)
        return b"%PDF-1.4"

    rig.storage.get_object_bytes.side_effect = get_bytes

    await rig.run()

    rig.store.activate_collection.assert_awaited_once()
    rig.mark_indexed.assert_awaited_once_with("fine", 1)
    document_id, state = rig.update_status.await_args.args
    assert (document_id, state) == ("gone", "failed")
    assert "upload it again" in rig.update_status.await_args.kwargs["error_message"]


async def test_a_document_deleted_during_the_rebuild_is_purged_before_the_switch() -> None:
    document = _document("std")
    rig = _Rig([document], {"std": _stored("a")})

    async def delete_midway(pdf_bytes: bytes) -> list[Chunk]:
        document.deleted_at = "now"
        return [Chunk(text="rechunked", page=1)]

    rig.build_standard.side_effect = delete_midway

    await rig.run()

    rig.store.delete_chunks_for_document.assert_awaited_once_with("std")


async def test_rebuild_bounds_concurrency() -> None:
    """No more than _MAX_CONCURRENT_REINDEX documents are ever in flight at
    once, even when the batch is larger."""
    rig = _Rig([_document(f"doc-{i}") for i in range(6)], {})
    in_flight = 0
    max_observed = 0
    release = asyncio.Event()

    async def get_bytes(key: str) -> bytes:
        nonlocal in_flight, max_observed
        in_flight += 1
        max_observed = max(max_observed, in_flight)
        if in_flight >= reindex_module._MAX_CONCURRENT_REINDEX:
            release.set()
        await release.wait()
        in_flight -= 1
        return b"%PDF-1.4"

    rig.storage.get_object_bytes = get_bytes

    await rig.run()

    assert max_observed <= reindex_module._MAX_CONCURRENT_REINDEX
    assert get_rebuild_status()["processed"] == 6


async def test_rebuild_and_ingestion_wait_for_each_other() -> None:
    order: list[str] = []
    ingesting = asyncio.Event()

    async def ingest(name: str) -> None:
        async with index_lock.writing():
            order.append(f"{name} start")
            ingesting.set()
            await asyncio.sleep(0.3)
            order.append(f"{name} end")

    async def rebuild() -> None:
        async with index_lock.rebuilding():
            order.append("rebuild start")
            await asyncio.sleep(0.3)
            order.append("rebuild end")

    first = asyncio.create_task(ingest("first"))
    await ingesting.wait()
    job = asyncio.create_task(rebuild())
    await asyncio.sleep(0.05)
    later = asyncio.create_task(ingest("later"))
    await asyncio.gather(first, job, later)

    assert order == [
        "first start", "first end", "rebuild start", "rebuild end", "later start", "later end",
    ]


def test_get_rebuild_status_returns_a_copy_not_the_live_dict() -> None:
    status = get_rebuild_status()
    status["status"] = "mutated"

    assert reindex_module._job["status"] == "idle"
