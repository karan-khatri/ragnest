from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from typing import Any
from urllib.parse import unquote_plus

from app.services.chunking import get_chunker
from app.services.chunking.base import Chunk
from app.services.documents import document_id_from_key, get_document, update_status
from app.services.embeddings import EmbeddingError, EmbeddingProvider, get_embeddings
from app.services.pdf_extraction import extract_pages, is_valid_pdf
from app.services.sqs import get_queue
from app.services.storage import get_storage
from app.services.vector_store import get_vector_store

logger = logging.getLogger(__name__)

# Chunkers bound chunk size by characters, but the embedding model's context
# limit is in tokens - dense/garbled text (OCR artifacts, non-Latin scripts,
# broken PDF font mappings) can pack far more tokens per character than
# typical English, so a character-bounded chunk can still overflow the
# model's context window.
_MAX_CHUNK_SPLIT_DEPTH = 3
_MIN_SPLITTABLE_CHUNK_LENGTH = 50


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

    async def _embed_chunk(
        self,
        embeddings_client: EmbeddingProvider,
        chunk: Chunk,
        document_id: str,
        depth: int = 0,
    ) -> list[tuple[Chunk, list[float]]]:
        """Embeds one chunk, recursively splitting it in half on a context-
        length overflow rather than losing the whole document to one dense
        chunk. Gives up (dropping just that piece, with a warning) once too
        deep or too small to usefully split further. A split keeps the
        parent's page/section on both halves."""
        try:
            vector = await embeddings_client.embed(chunk.text)
            return [(chunk, vector)]
        except EmbeddingError as exc:
            can_split = depth < _MAX_CHUNK_SPLIT_DEPTH and len(chunk.text) > _MIN_SPLITTABLE_CHUNK_LENGTH
            if can_split and "context length" in str(exc).lower():
                midpoint = len(chunk.text) // 2
                left_chunk = Chunk(text=chunk.text[:midpoint], page=chunk.page, section=chunk.section)
                right_chunk = Chunk(text=chunk.text[midpoint:], page=chunk.page, section=chunk.section)
                left = await self._embed_chunk(embeddings_client, left_chunk, document_id, depth + 1)
                right = await self._embed_chunk(embeddings_client, right_chunk, document_id, depth + 1)
                return left + right
            logger.warning(
                "Skipping a chunk for document %s that could not be embedded: %s", document_id, exc
            )
            return []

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

            # pypdf's extract_text() is pure-Python and synchronous - for a
            # dense/adversarial PDF (up to the 50MB cap) this can take long
            # enough to stall the whole process's event loop, since this
            # worker runs in the same process as the FastAPI app (see
            # main.py) - blocking chat/auth/every other tenant's requests
            # for the duration. Thread it like every other blocking call
            # already is (S3, SQS, Weaviate, sentence-transformers).
            pages = await asyncio.to_thread(extract_pages, pdf_bytes)
            chunks = await get_chunker().chunk(pages)
            if not chunks:
                raise ValueError("No extractable text found in PDF")

            embeddings_client = await get_embeddings()
            embedded: list[tuple[Chunk, list[float]]] = []
            for chunk in chunks:
                embedded.extend(await self._embed_chunk(embeddings_client, chunk, document_id))

            if not embedded:
                raise ValueError("No chunks could be embedded")

            embedded_texts = [chunk.text for chunk, _ in embedded]
            vectors = [vector for _, vector in embedded]
            embedded_pages = [chunk.page for chunk, _ in embedded]
            embedded_sections = [chunk.section for chunk, _ in embedded]

            await get_vector_store().upsert_chunks(
                document_id,
                document.user_id,
                document.workspace_id,
                document.conversation_id,
                document.original_filename,
                embedded_texts,
                vectors,
                embedded_pages,
                embedded_sections,
            )
            await update_status(document_id, "completed", chunk_count=len(embedded_texts))
            logger.info(
                "Completed processing document %s (%d/%d chunks embedded)",
                document_id, len(embedded_texts), len(chunks),
            )
        except Exception as exc:
            logger.exception("Failed to process document %s", document_id)
            await update_status(document_id, "failed", error_message=str(exc))
