from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from app.services.chunking.base import Chunk
from app.services.embeddings import EmbeddingError
from app.services.pdf_extraction import PageText
from app.workers.pdf_worker import PDFIngestionWorker

PDF_HEADER = b"%PDF-1.4\n%%EOF"
NOT_A_PDF = b"not a pdf at all"


def _fake_document(
    document_id: str,
    filename: str = "sample.pdf",
    user_id: str = "owner-1",
    workspace_id: str = "workspace-1",
    conversation_id: str | None = None,
) -> MagicMock:
    document = MagicMock()
    document.id = document_id
    document.original_filename = filename
    document.user_id = user_id
    document.workspace_id = workspace_id
    document.conversation_id = conversation_id
    return document


def _s3_event_record(key: str) -> dict[str, Any]:
    return {"s3": {"bucket": {"name": "ragnest-files"}, "object": {"key": key}}}


def _fake_chunker(chunks: list[str] | list[Chunk]) -> MagicMock:
    resolved = [c if isinstance(c, Chunk) else Chunk(text=c, page=1) for c in chunks]
    chunker = MagicMock()
    chunker.chunk = AsyncMock(return_value=resolved)
    return chunker


async def test_process_record_valid_pdf_completes_and_upserts() -> None:
    document_id = "doc-123"
    key = f"uploads/{document_id}/sample.pdf"

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = AsyncMock(return_value=PDF_HEADER)
    fake_storage.delete_object = AsyncMock()

    fake_embeddings = MagicMock()
    fake_embeddings.embed = AsyncMock(return_value=[0.1, 0.2, 0.3])

    fake_vector_store = MagicMock()
    fake_vector_store.upsert_chunks = AsyncMock()

    fake_update_status = AsyncMock()

    worker = PDFIngestionWorker()

    with (
        patch("app.workers.pdf_worker.get_storage", return_value=fake_storage),
        patch("app.workers.pdf_worker.get_embeddings", return_value=fake_embeddings),
        patch("app.workers.pdf_worker.get_vector_store", return_value=fake_vector_store),
        patch(
            "app.workers.pdf_worker.get_document",
            AsyncMock(return_value=_fake_document(document_id)),
        ),
        patch("app.workers.pdf_worker.update_status", fake_update_status),
        patch(
            "app.workers.pdf_worker.extract_pages",
            return_value=[PageText(page=1, text="hello world, this is pdf text")],
        ),
    ):
        await worker._process_record(_s3_event_record(key))

    fake_vector_store.upsert_chunks.assert_awaited_once_with(
        document_id,
        "owner-1",
        "workspace-1",
        None,
        "sample.pdf",
        ["hello world, this is pdf text"],
        [[0.1, 0.2, 0.3]],
        [1],
        [None],
    )
    fake_update_status.assert_any_await(document_id, "processing")
    last_call = fake_update_status.await_args_list[-1]
    assert last_call.args == (document_id, "completed")
    assert last_call.kwargs == {"chunk_count": 1}


async def test_process_record_rejects_non_pdf() -> None:
    document_id = "doc-456"
    key = f"uploads/{document_id}/fake.pdf"

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = AsyncMock(return_value=NOT_A_PDF)
    fake_storage.delete_object = AsyncMock()

    fake_update_status = AsyncMock()

    worker = PDFIngestionWorker()

    with (
        patch("app.workers.pdf_worker.get_storage", return_value=fake_storage),
        patch("app.workers.pdf_worker.update_status", fake_update_status),
    ):
        await worker._process_record(_s3_event_record(key))

    fake_storage.delete_object.assert_awaited_once_with(key)
    fake_update_status.assert_awaited_once_with(
        document_id, "rejected", error_message="Uploaded file is not a valid PDF"
    )


async def test_process_record_splits_a_chunk_that_exceeds_the_context_length() -> None:
    document_id = "doc-dense"
    key = f"uploads/{document_id}/dense.pdf"

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = AsyncMock(return_value=PDF_HEADER)

    async def fake_embed(text: str) -> list[float]:
        if len(text) > 100:
            raise EmbeddingError(
                "Ollama embeddings request failed (500): the input length exceeds the context length"
            )
        return [0.1]

    fake_embeddings = MagicMock()
    fake_embeddings.embed = fake_embed

    fake_vector_store = MagicMock()
    fake_vector_store.upsert_chunks = AsyncMock()
    fake_update_status = AsyncMock()

    worker = PDFIngestionWorker()

    with (
        patch("app.workers.pdf_worker.get_storage", return_value=fake_storage),
        patch("app.workers.pdf_worker.get_embeddings", return_value=fake_embeddings),
        patch("app.workers.pdf_worker.get_vector_store", return_value=fake_vector_store),
        patch(
            "app.workers.pdf_worker.get_document",
            AsyncMock(return_value=_fake_document(document_id)),
        ),
        patch("app.workers.pdf_worker.update_status", fake_update_status),
        # chunk_size default (1000) won't split this on its own - the single
        # 200-char chunk is what needs recursive splitting once embedding fails.
        patch("app.workers.pdf_worker.extract_pages", return_value=[PageText(page=1, text="x" * 200)]),
    ):
        await worker._process_record(_s3_event_record(key))

    embedded_texts = fake_vector_store.upsert_chunks.call_args.args[5]
    assert len(embedded_texts) == 2
    assert "".join(embedded_texts) == "x" * 200
    last_call = fake_update_status.await_args_list[-1]
    assert last_call.args == (document_id, "completed")
    assert last_call.kwargs == {"chunk_count": 2}


async def test_process_record_skips_an_unembeddable_chunk_but_completes_with_the_rest() -> None:
    document_id = "doc-mixed"
    key = f"uploads/{document_id}/mixed.pdf"

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = AsyncMock(return_value=PDF_HEADER)

    async def fake_embed(text: str) -> list[float]:
        if text == "bad chunk":
            raise EmbeddingError("Ollama embeddings request failed (500): unrecoverable error")
        return [0.5]

    fake_embeddings = MagicMock()
    fake_embeddings.embed = fake_embed

    fake_vector_store = MagicMock()
    fake_vector_store.upsert_chunks = AsyncMock()
    fake_update_status = AsyncMock()

    worker = PDFIngestionWorker()

    with (
        patch("app.workers.pdf_worker.get_storage", return_value=fake_storage),
        patch("app.workers.pdf_worker.get_embeddings", return_value=fake_embeddings),
        patch("app.workers.pdf_worker.get_vector_store", return_value=fake_vector_store),
        patch(
            "app.workers.pdf_worker.get_document",
            AsyncMock(return_value=_fake_document(document_id)),
        ),
        patch("app.workers.pdf_worker.update_status", fake_update_status),
        patch(
            "app.workers.pdf_worker.get_chunker",
            return_value=_fake_chunker(["good chunk", "bad chunk"]),
        ),
        patch(
            "app.workers.pdf_worker.extract_pages",
            return_value=[PageText(page=1, text="irrelevant, the chunker is mocked")],
        ),
    ):
        await worker._process_record(_s3_event_record(key))

    embedded_texts = fake_vector_store.upsert_chunks.call_args.args[5]
    assert embedded_texts == ["good chunk"]
    last_call = fake_update_status.await_args_list[-1]
    assert last_call.args == (document_id, "completed")
    assert last_call.kwargs == {"chunk_count": 1}


async def test_process_record_fails_document_when_every_chunk_is_unembeddable() -> None:
    document_id = "doc-allbad"
    key = f"uploads/{document_id}/allbad.pdf"

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = AsyncMock(return_value=PDF_HEADER)

    async def fake_embed(text: str) -> list[float]:
        raise EmbeddingError("Ollama embeddings request failed (500): unrecoverable error")

    fake_embeddings = MagicMock()
    fake_embeddings.embed = fake_embed
    fake_update_status = AsyncMock()

    worker = PDFIngestionWorker()

    with (
        patch("app.workers.pdf_worker.get_storage", return_value=fake_storage),
        patch("app.workers.pdf_worker.get_embeddings", return_value=fake_embeddings),
        patch(
            "app.workers.pdf_worker.get_document",
            AsyncMock(return_value=_fake_document(document_id)),
        ),
        patch("app.workers.pdf_worker.update_status", fake_update_status),
        patch("app.workers.pdf_worker.get_chunker", return_value=_fake_chunker(["bad chunk"])),
        patch(
            "app.workers.pdf_worker.extract_pages",
            return_value=[PageText(page=1, text="irrelevant, the chunker is mocked")],
        ),
    ):
        await worker._process_record(_s3_event_record(key))

    last_call = fake_update_status.await_args_list[-1]
    assert last_call.args == (document_id, "failed")
    assert "No chunks could be embedded" in last_call.kwargs["error_message"]
