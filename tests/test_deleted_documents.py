"""A deleted document must leave nothing searchable behind, however the delete
and its indexing happen to interleave."""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.db.models import Document
from app.services import documents
from app.services.chunking.base import Chunk
from app.services.ingestion import ingest_document
from app.services.users import create_user
from app.services.workspaces import create_personal_workspace
from app.workers.pdf_worker import PDFIngestionWorker

pytestmark = pytest.mark.usefixtures("test_db")


class _Index:
    """Stands in for the vector store and file storage, remembering what is kept."""

    def __init__(self) -> None:
        self.chunks: set[str] = set()
        self.during_upsert: AsyncMock | None = None
        self.store = MagicMock()
        self.store.upsert_chunks = self._upsert
        self.store.delete_chunks_for_document = self._delete
        self.storage = MagicMock(delete_object=AsyncMock(), get_object_bytes=AsyncMock(return_value=b"%PDF-1.4"))

    async def _upsert(self, document_id: str, *_args: object, **_kwargs: object) -> None:
        if self.during_upsert is not None:
            await self.during_upsert()
        self.chunks.add(document_id)

    async def _delete(self, document_id: str) -> None:
        self.chunks.discard(document_id)


@pytest.fixture
def index() -> Iterator[_Index]:
    fake = _Index()
    with (
        patch("app.services.documents.get_vector_store", return_value=fake.store),
        patch("app.services.ingestion.get_vector_store", return_value=fake.store),
        patch("app.services.documents.get_storage", return_value=fake.storage),
        patch("app.workers.pdf_worker.get_storage", return_value=fake.storage),
        patch("app.workers.pdf_worker.get_queue", return_value=MagicMock()),
        patch("app.services.ingestion.build_standard_chunks", AsyncMock(return_value=[Chunk(text="x", page=1)])),
    ):
        yield fake


async def _document() -> Document:
    user = await create_user("deleter@example.com", "supersecret1")
    workspace = await create_personal_workspace(user.id)
    return await documents.create_document("a.pdf", user.id, workspace.id)


async def _status(document_id: str) -> str:
    row = await documents.get_document(document_id)
    assert row is not None
    return row.status


@pytest.mark.parametrize("moment", ["while embedding", "while storing"])
async def test_a_document_deleted_during_indexing_leaves_no_chunks(index: _Index, moment: str) -> None:
    document = await _document()

    async def delete() -> None:
        await documents.delete_document(document.id)

    async def embed(_document_id: str, chunks: list[Chunk]) -> list[tuple[Chunk, list[float]]]:
        if moment == "while embedding":
            await delete()
        return [(chunk, [0.1]) for chunk in chunks]

    if moment == "while storing":
        index.during_upsert = AsyncMock(side_effect=delete)
    with patch("app.services.ingestion.embed_chunks", embed):
        await ingest_document(document, b"%PDF-1.4")

    assert index.chunks == set()
    assert await _status(document.id) != "completed"


async def test_a_partly_failed_store_of_a_deleted_document_is_cleaned_up(index: _Index) -> None:
    document = await _document()

    async def store_then_fail(document_id: str, *_args: object, **_kwargs: object) -> None:
        await documents.delete_document(document_id)
        index.chunks.add(document_id)
        raise RuntimeError("half the chunks failed")

    index.store.upsert_chunks = store_then_fail
    embedded = AsyncMock(return_value=[(Chunk(text="x", page=1), [0.1])])
    with patch("app.services.ingestion.embed_chunks", embedded), pytest.raises(RuntimeError):
        await ingest_document(document, b"%PDF-1.4")

    assert index.chunks == set()


@pytest.mark.parametrize("prefix", ["uploads", "parsed"])
async def test_an_upload_for_a_deleted_document_is_discarded(index: _Index, prefix: str) -> None:
    document = await _document()
    await documents.delete_document(document.id)
    index.chunks.add(document.id)  # left behind, for example by a crash mid-indexing
    index.storage.delete_object.reset_mock()
    key = f"{prefix}/{document.id}/file"

    with patch("app.workers.pdf_worker.ingest_document", AsyncMock()) as ingest:
        await PDFIngestionWorker()._process_record({"s3": {"object": {"key": key}}})

    ingest.assert_not_awaited()
    assert index.chunks == set()
    assert index.storage.delete_object.await_count == 2  # the PDF and the parsed ZIP
    assert await _status(document.id) == "pending"
