from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import Awaitable
from typing import Any
from urllib.parse import unquote_plus

from app.services import index_lock
from app.services.documents import (
    discard_if_deleted,
    document_id_from_key,
    get_document,
    update_status,
)
from app.services.infra import ensure_messaging_infrastructure
from app.services.ingestion import ingest_document, ingest_parsed_document
from app.services.llm_calls import log_in_background
from app.services.monitoring import record_ingestion
from app.services.pdf_extraction import is_valid_pdf
from app.services.sqs import get_queue
from app.services.storage import get_storage

logger = logging.getLogger(__name__)

# Docling output for a document is uploaded to parsed/<document_id>/parts.zip
# (see api/v1/endpoints/pdfs.py) and arrives through the same S3 -> SQS path as
# the PDF itself; the key prefix says which of the two it is.
PARSED_KEY_PREFIX = "parsed/"


async def _recorded(document_id: str, indexing: Awaitable[None]) -> None:
    """Runs an indexing attempt, noting how long it took and whether it worked."""
    start = time.perf_counter()
    error: str | None = "Indexing was interrupted before it finished"
    try:
        await indexing
        error = None
    except Exception as exc:
        error = str(exc)
        raise
    finally:
        duration_ms = int((time.perf_counter() - start) * 1000)
        log_in_background(record_ingestion(document_id, duration_ms, error), "indexing run")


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
                try:
                    await ensure_messaging_infrastructure()
                except Exception:
                    logger.warning("Storage/queue still unavailable", exc_info=True)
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
            # Waits while Rebuild Index is running.
            async with index_lock.writing():
                await self._process_record(record)

        await self._queue.delete_message(receipt_handle)

    async def _process_record(self, record: dict[str, Any]) -> None:
        storage = get_storage()
        key = unquote_plus(record["s3"]["object"]["key"])
        document_id = document_id_from_key(key)

        # An upload through a link that outlived its document, or a message
        # redelivered after the delete: remove it rather than index it.
        if await discard_if_deleted(document_id):
            return

        if key.startswith(PARSED_KEY_PREFIX):
            await self._process_parsed_record(key, document_id)
            return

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

        try:
            document = await get_document(document_id)
            if document is None:
                raise ValueError(f"No document record found for {document_id}")
            if document.status == "completed":
                # The same upload announced again (redelivered, or the file was
                # restored into storage): it is already indexed.
                logger.info("Document %s is already indexed - ignoring a repeated event", document_id)
                return
            if document.parser == "docling":
                # Structured parsing happens offline (Colab); nothing more to
                # do until the parsed JSON arrives. The queue doesn't guarantee
                # order, so if the JSON was handled first, leave its outcome.
                if document.status == "pending":
                    await update_status(document_id, "awaiting_parse")
                    logger.info("Document %s is waiting for its Docling JSON", document_id)
                return
            await update_status(document_id, "processing")
            await _recorded(document_id, ingest_document(document, pdf_bytes))
        except Exception as exc:
            logger.exception("Failed to process document %s", document_id)
            await update_status(document_id, "failed", error_message=str(exc))

    async def _process_parsed_record(self, key: str, document_id: str) -> None:
        storage = get_storage()
        try:
            document = await get_document(document_id)
            if document is None:
                raise ValueError(f"No document record found for {document_id}")
            if document.parser != "docling":
                raise ValueError("Parsed output was uploaded for a document that is not a Docling document")
            if document.status == "completed":
                logger.info("Document %s is already indexed - ignoring a repeated event", document_id)
                return
            await update_status(document_id, "processing")
            parsed_bytes = await storage.get_object_bytes(key)
            pdf_bytes = await storage.get_object_bytes(document.s3_key)
            await _recorded(document_id, ingest_parsed_document(document, pdf_bytes, parsed_bytes))
        except Exception as exc:
            logger.exception("Failed to process parsed output for document %s", document_id)
            await update_status(document_id, "failed", error_message=str(exc))
