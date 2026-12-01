from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.chunking.base import Chunk
from app.services.embeddings import EmbeddingError
from app.services.ingestion import ingest_document
from app.services.pdf_extraction import PageText
from app.services.rag_settings import RuntimeRagConfig

PDF_HEADER = b"%PDF-1.4\n%%EOF"


@pytest.fixture(autouse=True)
def _documents_are_not_deleted() -> Iterator[None]:
    """These tests use stand-in documents with no database behind them."""
    with patch("app.services.ingestion.discard_if_deleted", AsyncMock(return_value=False)):
        yield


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


def _fake_chunker(chunks: list[str] | list[Chunk]) -> MagicMock:
    resolved = [c if isinstance(c, Chunk) else Chunk(text=c, page=1) for c in chunks]
    chunker = MagicMock()
    chunker.chunk = AsyncMock(return_value=resolved)
    return chunker


def _fake_runtime() -> RuntimeRagConfig:
    return MagicMock(  # type: ignore[return-value]
        index_config_id="index-config-1", pipeline_id="pipeline-1", chunking_strategy="char",
        chunk_size=1000, chunk_overlap=200,
    )


def _fake_embedder(embed: object) -> MagicMock:
    """Mirrors EmbeddingProvider's default embed_documents(): one embed()
    call per text, so an embed() that raises makes the whole batch raise -
    which is what sends ingestion into its per-chunk splitting fallback."""
    embedder = MagicMock()
    embedder.embed = embed

    async def embed_documents(texts: list[str]) -> list[list[float]]:
        return [await embedder.embed(text) for text in texts]

    embedder.embed_documents = embed_documents
    return embedder


async def test_ingest_document_completes_and_upserts() -> None:
    document = _fake_document("doc-123")

    fake_embeddings = _fake_embedder(AsyncMock(return_value=[0.1, 0.2, 0.3]))

    fake_vector_store = MagicMock()
    fake_vector_store.upsert_chunks = AsyncMock()
    fake_vector_store.delete_chunks_for_document = AsyncMock()

    fake_update_status = AsyncMock()

    with (
        patch("app.services.ingestion.get_embeddings", return_value=fake_embeddings),
        patch("app.services.ingestion.get_vector_store", return_value=fake_vector_store),
        patch("app.services.ingestion.update_status", fake_update_status),
        patch("app.services.ingestion.get_runtime_settings", return_value=_fake_runtime()),
        patch("app.services.chunking.get_runtime_settings", return_value=_fake_runtime()),
        patch("app.services.chunking.char.get_runtime_settings", return_value=_fake_runtime()),
        patch(
            "app.services.ingestion.extract_pages",
            return_value=[PageText(page=1, text="hello world, this is pdf text")],
        ),
    ):
        await ingest_document(document, PDF_HEADER)

    # Whatever an earlier run stored is replaced, not added to.
    fake_vector_store.delete_chunks_for_document.assert_awaited_once_with("doc-123")
    fake_vector_store.upsert_chunks.assert_awaited_once_with(
        "doc-123",
        "owner-1",
        "workspace-1",
        None,
        "sample.pdf",
        ["hello world, this is pdf text"],
        [[0.1, 0.2, 0.3]],
        [1],
        [None],
        page_labels=[None],
        parent_keys=[None],
    )
    fake_update_status.assert_awaited_once_with(
        "doc-123",
        "completed",
        chunk_count=1,
        index_config_id="index-config-1",
        pipeline_id="pipeline-1",
    )


async def test_ingest_document_splits_a_chunk_that_exceeds_the_context_length() -> None:
    document = _fake_document("doc-dense")

    async def fake_embed(text: str) -> list[float]:
        if len(text) > 100:
            raise EmbeddingError(
                "Ollama embeddings request failed (500): the input length exceeds the context length"
            )
        return [0.1]

    fake_embeddings = _fake_embedder(fake_embed)

    fake_vector_store = MagicMock()
    fake_vector_store.upsert_chunks = AsyncMock()
    fake_vector_store.delete_chunks_for_document = AsyncMock()
    fake_update_status = AsyncMock()

    with (
        patch("app.services.ingestion.get_embeddings", return_value=fake_embeddings),
        patch("app.services.ingestion.get_vector_store", return_value=fake_vector_store),
        patch("app.services.ingestion.update_status", fake_update_status),
        patch("app.services.ingestion.get_runtime_settings", return_value=_fake_runtime()),
        patch("app.services.chunking.get_runtime_settings", return_value=_fake_runtime()),
        patch("app.services.chunking.char.get_runtime_settings", return_value=_fake_runtime()),
        # chunk_size default (1000) won't split this on its own - the single
        # 200-char chunk is what needs recursive splitting once embedding fails.
        patch("app.services.ingestion.extract_pages", return_value=[PageText(page=1, text="x" * 200)]),
    ):
        await ingest_document(document, PDF_HEADER)

    embedded_texts = fake_vector_store.upsert_chunks.call_args.args[5]
    assert len(embedded_texts) == 2
    assert "".join(embedded_texts) == "x" * 200
    fake_update_status.assert_awaited_once_with(
        "doc-dense",
        "completed",
        chunk_count=2,
        index_config_id="index-config-1",
        pipeline_id="pipeline-1",
    )


async def test_ingest_document_skips_an_unembeddable_chunk_but_completes_with_the_rest() -> None:
    document = _fake_document("doc-mixed")

    async def fake_embed(text: str) -> list[float]:
        if text == "bad chunk":
            raise EmbeddingError("Ollama embeddings request failed (500): unrecoverable error")
        return [0.5]

    fake_embeddings = _fake_embedder(fake_embed)

    fake_vector_store = MagicMock()
    fake_vector_store.upsert_chunks = AsyncMock()
    fake_vector_store.delete_chunks_for_document = AsyncMock()
    fake_update_status = AsyncMock()

    with (
        patch("app.services.ingestion.get_embeddings", return_value=fake_embeddings),
        patch("app.services.ingestion.get_vector_store", return_value=fake_vector_store),
        patch("app.services.ingestion.update_status", fake_update_status),
        patch("app.services.ingestion.get_runtime_settings", return_value=_fake_runtime()),
        patch("app.services.ingestion.get_chunker", return_value=_fake_chunker(["good chunk", "bad chunk"])),
        patch(
            "app.services.ingestion.extract_pages",
            return_value=[PageText(page=1, text="irrelevant, the chunker is mocked")],
        ),
    ):
        await ingest_document(document, PDF_HEADER)

    embedded_texts = fake_vector_store.upsert_chunks.call_args.args[5]
    assert embedded_texts == ["good chunk"]
    fake_update_status.assert_awaited_once_with(
        "doc-mixed",
        "completed",
        chunk_count=1,
        index_config_id="index-config-1",
        pipeline_id="pipeline-1",
    )


async def test_ingest_document_raises_when_every_chunk_is_unembeddable() -> None:
    document = _fake_document("doc-allbad")

    async def fake_embed(text: str) -> list[float]:
        raise EmbeddingError("Ollama embeddings request failed (500): unrecoverable error")

    fake_embeddings = _fake_embedder(fake_embed)

    with (
        patch("app.services.ingestion.get_embeddings", return_value=fake_embeddings),
        patch("app.services.ingestion.get_chunker", return_value=_fake_chunker(["bad chunk"])),
        patch(
            "app.services.ingestion.extract_pages",
            return_value=[PageText(page=1, text="irrelevant, the chunker is mocked")],
        ),
        pytest.raises(ValueError, match="No chunks could be embedded"),
    ):
        await ingest_document(document, PDF_HEADER)


async def test_ingest_document_raises_when_no_extractable_text() -> None:
    document = _fake_document("doc-empty")

    with (
        patch("app.services.ingestion.get_chunker", return_value=_fake_chunker([])),
        patch("app.services.ingestion.extract_pages", return_value=[PageText(page=1, text="")]),
        pytest.raises(ValueError, match="No extractable text found in PDF"),
    ):
        await ingest_document(document, PDF_HEADER)
