from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from app.workers.pdf_worker import PDFIngestionWorker

PDF_HEADER = b"%PDF-1.4\n%%EOF"
NOT_A_PDF = b"not a pdf at all"


def _fake_document(document_id: str) -> MagicMock:
    document = MagicMock()
    document.id = document_id
    return document


def _s3_event_record(key: str) -> dict[str, Any]:
    return {"s3": {"bucket": {"name": "ragnest-files"}, "object": {"key": key}}}


async def test_process_record_fetches_validates_and_calls_ingest_document() -> None:
    """PDFIngestionWorker._process_record()'s own responsibility, now that
    the actual chunk/embed/upsert work lives in services.ingestion.ingest_
    document() (see test_ingestion.py): fetch the S3 object, validate it's a
    real PDF, mark "processing", and hand off to ingest_document() - which
    itself marks "completed" once it succeeds (not asserted here, since
    ingest_document is mocked as a unit)."""
    document_id = "doc-123"
    key = f"uploads/{document_id}/sample.pdf"
    document = _fake_document(document_id)

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = AsyncMock(return_value=PDF_HEADER)
    fake_ingest_document = AsyncMock()
    fake_update_status = AsyncMock()

    worker = PDFIngestionWorker()

    with (
        patch("app.workers.pdf_worker.get_storage", return_value=fake_storage),
        patch("app.workers.pdf_worker.get_document", AsyncMock(return_value=document)),
        patch("app.workers.pdf_worker.update_status", fake_update_status),
        patch("app.workers.pdf_worker.ingest_document", fake_ingest_document),
    ):
        await worker._process_record(_s3_event_record(key))

    fake_update_status.assert_any_await(document_id, "processing")
    fake_ingest_document.assert_awaited_once_with(document, PDF_HEADER)


async def test_process_record_rejects_non_pdf() -> None:
    document_id = "doc-456"
    key = f"uploads/{document_id}/fake.pdf"

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = AsyncMock(return_value=NOT_A_PDF)
    fake_storage.delete_object = AsyncMock()

    fake_update_status = AsyncMock()
    fake_ingest_document = AsyncMock()

    worker = PDFIngestionWorker()

    with (
        patch("app.workers.pdf_worker.get_storage", return_value=fake_storage),
        patch("app.workers.pdf_worker.update_status", fake_update_status),
        patch("app.workers.pdf_worker.ingest_document", fake_ingest_document),
    ):
        await worker._process_record(_s3_event_record(key))

    fake_storage.delete_object.assert_awaited_once_with(key)
    fake_update_status.assert_awaited_once_with(
        document_id, "rejected", error_message="Uploaded file is not a valid PDF"
    )
    fake_ingest_document.assert_not_awaited()


async def test_process_record_marks_failed_when_ingest_document_raises() -> None:
    document_id = "doc-789"
    key = f"uploads/{document_id}/sample.pdf"

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = AsyncMock(return_value=PDF_HEADER)
    fake_update_status = AsyncMock()

    worker = PDFIngestionWorker()

    with (
        patch("app.workers.pdf_worker.get_storage", return_value=fake_storage),
        patch("app.workers.pdf_worker.get_document", AsyncMock(return_value=_fake_document(document_id))),
        patch("app.workers.pdf_worker.update_status", fake_update_status),
        patch("app.workers.pdf_worker.ingest_document", AsyncMock(side_effect=ValueError("boom"))),
    ):
        await worker._process_record(_s3_event_record(key))

    last_call = fake_update_status.await_args_list[-1]
    assert last_call.args == (document_id, "failed")
    assert last_call.kwargs == {"error_message": "boom"}


async def test_process_record_fails_document_when_it_no_longer_exists() -> None:
    document_id = "doc-gone"
    key = f"uploads/{document_id}/sample.pdf"

    fake_storage = MagicMock()
    fake_storage.get_object_bytes = AsyncMock(return_value=PDF_HEADER)
    fake_update_status = AsyncMock()
    fake_ingest_document = AsyncMock()

    worker = PDFIngestionWorker()

    with (
        patch("app.workers.pdf_worker.get_storage", return_value=fake_storage),
        patch("app.workers.pdf_worker.get_document", AsyncMock(return_value=None)),
        patch("app.workers.pdf_worker.update_status", fake_update_status),
        patch("app.workers.pdf_worker.ingest_document", fake_ingest_document),
    ):
        await worker._process_record(_s3_event_record(key))

    fake_ingest_document.assert_not_awaited()
    last_call = fake_update_status.await_args_list[-1]
    assert last_call.args == (document_id, "failed")
    assert f"No document record found for {document_id}" in last_call.kwargs["error_message"]
