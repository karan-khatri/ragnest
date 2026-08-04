from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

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
            "app.workers.pdf_worker.extract_text",
            return_value="hello world, this is pdf text",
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
