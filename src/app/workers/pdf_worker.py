from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any
from urllib.parse import unquote_plus

from app.services.documents import document_id_from_key, get_document, update_status
from app.services.ingestion import ingest_document
from app.services.pdf_extraction import is_valid_pdf
from app.services.sqs import get_queue
from app.services.storage import get_storage

logger = logging.getLogger(__name__)


class PDFIngestionWorker:
    def __init__(self) -> None:
        self._queue = get_queue()
        self._task: asyncio.Task[None] | None = None
        self._running = False

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run(), name="pdf-ingestion-worker")
        logger.info("PDF ingestion worker started")

    async def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        logger.info("PDF ingestion worker stopped")

    async def _run(self) -> None:
        while self._running:
            try:
                messages = await self._queue.receive_messages()
            except Exception:
                logger.exception("Failed to poll SQS - retrying shortly")
                await asyncio.sleep(5)
                continue

            for message in messages:
                try:
                    await self._process_message(message)
                except Exception:
                    logger.exception("Unhandled error processing SQS message")

    async def _process_message(self, message: dict[str, Any]) -> None:
        receipt_handle = message["ReceiptHandle"]
        try:
            body = json.loads(message["Body"])
            records = body.get("Records", [])
        except (KeyError, json.JSONDecodeError):
            logger.warning("Skipping malformed SQS message")
            await self._queue.delete_message(receipt_handle)
            return

        for record in records:
            await self._process_record(record)

        await self._queue.delete_message(receipt_handle)

    async def _process_record(self, record: dict[str, Any]) -> None:
        storage = get_storage()
        key = unquote_plus(record["s3"]["object"]["key"])
        document_id = document_id_from_key(key)

        try:
            pdf_bytes = await storage.get_object_bytes(key)
        except Exception:
            logger.exception("Failed to fetch %s from S3", key)
            await update_status(document_id, "failed", error_message="Could not fetch uploaded object")
            return

        if not is_valid_pdf(pdf_bytes[:5]):
            await storage.delete_object(key)
            await update_status(
                document_id, "rejected", error_message="Uploaded file is not a valid PDF"
            )
            logger.warning("Rejected non-PDF upload for document %s", document_id)
            return

        await update_status(document_id, "processing")

        try:
            document = await get_document(document_id)
            if document is None:
                raise ValueError(f"No document record found for {document_id}")
            await ingest_document(document, pdf_bytes)
        except Exception as exc:
            logger.exception("Failed to process document %s", document_id)
            await update_status(document_id, "failed", error_message=str(exc))
