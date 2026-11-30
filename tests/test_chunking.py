from __future__ import annotations

from collections.abc import Awaitable, Callable
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import app.services.chunking as chunking_module
from app.services.chunking import get_chunker
from app.services.chunking.char import CharChunker
from app.services.chunking.semantic import SemanticChunker, _detect_sections
from app.services.pdf_extraction import PageText


def _pages(text: str, page: int = 1) -> list[PageText]:
    return [PageText(page=page, text=text)]


async def test_char_chunker_splits_with_overlap() -> None:
    settings = MagicMock(chunk_size=4, chunk_overlap=2)
    with patch("app.services.chunking.char.get_runtime_settings", return_value=settings):
        chunks = await CharChunker().chunk(_pages("abcdefghij"))

    assert [c.text for c in chunks] == ["abcd", "cdef", "efgh", "ghij"]
    assert all(c.page == 1 and c.section is None for c in chunks)


async def test_char_chunker_empty_input_returns_no_chunks() -> None:
    settings = MagicMock(chunk_size=10, chunk_overlap=2)
    with patch("app.services.chunking.char.get_runtime_settings", return_value=settings):
        chunks = await CharChunker().chunk(_pages("   "))

    assert chunks == []


async def test_char_chunker_shorter_than_chunk_size_returns_single_chunk() -> None:
    settings = MagicMock(chunk_size=100, chunk_overlap=10)
    with patch("app.services.chunking.char.get_runtime_settings", return_value=settings):
        chunks = await CharChunker().chunk(_pages("short"))

    assert [c.text for c in chunks] == ["short"]


async def test_char_chunker_attributes_chunks_to_their_source_page() -> None:
    settings = MagicMock(chunk_size=8, chunk_overlap=0)
    pages = [PageText(page=1, text="a" * 10), PageText(page=2, text="b" * 10)]
    with patch("app.services.chunking.char.get_runtime_settings", return_value=settings):
        chunks = await CharChunker().chunk(pages)

    assert chunks[0].page == 1
    assert chunks[-1].page == 2


def test_detect_sections_splits_on_headings() -> None:
    text = "Section 1: Alpha\nFirst sentence.\nSection 2: Beta\nSecond sentence."

    sections = _detect_sections(text)

    assert [heading for heading, _, _ in sections] == ["Section 1: Alpha", "Section 2: Beta"]
    assert sections[0][1] == "First sentence."
    assert sections[1][1] == "Second sentence."


def test_detect_sections_keeps_preamble_before_first_heading() -> None:
    text = "Intro line.\nSection 1: Alpha\nFirst sentence."

    sections = _detect_sections(text)

    assert sections[0][:2] == (None, "Intro line.")
    assert sections[1][:2] == ("Section 1: Alpha", "First sentence.")


def _fake_embeddings(embed: Callable[[str], Awaitable[list[float]]]) -> MagicMock:
    async def embed_documents(sentences: list[str]) -> list[list[float]]:
        return [await embed(sentence) for sentence in sentences]

    fake = MagicMock()
    fake.embed_documents = AsyncMock(side_effect=embed_documents)
    return fake


async def test_semantic_chunker_embeds_all_sentences_in_one_request() -> None:
    """One request per sentence took over 20 minutes for a one-page document
    on a rate-limited API."""
    text = "Section 1: Alpha\nAlpha one. Alpha two.\nSection 2: Beta\nBeta one. Beta two."

    async def fake_embed(sentence: str) -> list[float]:
        return [1.0, 0.0]

    fake_embeddings = _fake_embeddings(fake_embed)
    settings = MagicMock(semantic_similarity_threshold=0.5, chunk_size=1000)

    with (
        patch("app.services.chunking.semantic.get_runtime_settings", return_value=settings),
        patch("app.services.chunking.semantic.get_embeddings", return_value=fake_embeddings),
    ):
        await SemanticChunker().chunk(_pages(text))

    fake_embeddings.embed_documents.assert_awaited_once()
    assert len(fake_embeddings.embed_documents.await_args.args[0]) == 4
    fake_embeddings.embed.assert_not_called()


async def test_semantic_chunker_groups_similar_sentences_and_splits_on_topic_change() -> None:
    text = (
        "Section 1: Alpha\n"
        "Alpha sentence one. Alpha sentence two.\n"
        "Section 2: Beta\n"
        "Beta sentence one."
    )

    async def fake_embed(sentence: str) -> list[float]:
        return [1.0, 0.0] if "Alpha" in sentence else [0.0, 1.0]

    fake_embeddings = _fake_embeddings(fake_embed)
    settings = MagicMock(semantic_similarity_threshold=0.5, chunk_size=1000)

    with (
        patch("app.services.chunking.semantic.get_runtime_settings", return_value=settings),
        patch("app.services.chunking.semantic.get_embeddings", return_value=fake_embeddings),
    ):
        chunks = await SemanticChunker().chunk(_pages(text))

    assert len(chunks) == 2
    assert chunks[0].text.startswith("[Section 1: Alpha]")
    assert chunks[0].section == "Section 1: Alpha"
    assert chunks[0].page == 1
    assert "Alpha sentence one." in chunks[0].text
    assert "Alpha sentence two." in chunks[0].text
    assert chunks[1].text.startswith("[Section 2: Beta]")
    assert chunks[1].section == "Section 2: Beta"
    assert "Beta sentence one." in chunks[1].text


async def test_semantic_chunker_splits_within_a_section_on_similarity_drop() -> None:
    text = "Section 1: Mixed\nAlpha sentence one. Beta sentence one."

    async def fake_embed(sentence: str) -> list[float]:
        return [1.0, 0.0] if "Alpha" in sentence else [0.0, 1.0]

    fake_embeddings = _fake_embeddings(fake_embed)
    settings = MagicMock(semantic_similarity_threshold=0.5, chunk_size=1000)

    with (
        patch("app.services.chunking.semantic.get_runtime_settings", return_value=settings),
        patch("app.services.chunking.semantic.get_embeddings", return_value=fake_embeddings),
    ):
        chunks = await SemanticChunker().chunk(_pages(text))

    assert len(chunks) == 2
    assert "Alpha sentence one." in chunks[0].text
    assert "Beta sentence one." in chunks[1].text


async def test_semantic_chunker_attributes_chunks_across_a_page_break() -> None:
    pages = [
        PageText(page=1, text="Section 1: Alpha\nAlpha sentence one."),
        PageText(page=2, text="Section 2: Beta\nBeta sentence one."),
    ]

    async def fake_embed(sentence: str) -> list[float]:
        return [1.0, 0.0] if "Alpha" in sentence else [0.0, 1.0]

    fake_embeddings = _fake_embeddings(fake_embed)
    settings = MagicMock(semantic_similarity_threshold=0.5, chunk_size=1000)

    with (
        patch("app.services.chunking.semantic.get_runtime_settings", return_value=settings),
        patch("app.services.chunking.semantic.get_embeddings", return_value=fake_embeddings),
    ):
        chunks = await SemanticChunker().chunk(pages)

    assert len(chunks) == 2
    assert chunks[0].page == 1
    assert chunks[1].page == 2


async def test_semantic_chunker_empty_input_returns_no_chunks() -> None:
    settings = MagicMock(semantic_similarity_threshold=0.5, chunk_size=1000)

    with (
        patch("app.services.chunking.semantic.get_runtime_settings", return_value=settings),
        patch("app.services.chunking.semantic.get_embeddings", return_value=MagicMock()),
    ):
        chunks = await SemanticChunker().chunk(_pages("   "))

    assert chunks == []


def _reset_chunker_cache() -> None:
    chunking_module._cached_key = None
    chunking_module._cached_instance = None


def test_get_chunker_returns_char_chunker_for_default_setting() -> None:
    _reset_chunker_cache()
    fake_settings = MagicMock(chunking_strategy="char")

    with patch("app.services.chunking.get_runtime_settings", return_value=fake_settings):
        chunker = get_chunker()

    assert isinstance(chunker, CharChunker)
    _reset_chunker_cache()


def test_get_chunker_returns_semantic_chunker_when_configured() -> None:
    _reset_chunker_cache()
    fake_settings = MagicMock(chunking_strategy="semantic")

    with patch("app.services.chunking.get_runtime_settings", return_value=fake_settings):
        chunker = get_chunker()

    assert isinstance(chunker, SemanticChunker)
    _reset_chunker_cache()


def test_get_chunker_raises_for_unsupported_strategy() -> None:
    _reset_chunker_cache()
    fake_settings = MagicMock(chunking_strategy="made-up-strategy")

    with (
        patch("app.services.chunking.get_runtime_settings", return_value=fake_settings),
        pytest.raises(ValueError, match="Unsupported chunking strategy"),
    ):
        get_chunker()

    _reset_chunker_cache()


def test_get_chunker_reuses_the_cached_instance_when_strategy_is_unchanged() -> None:
    _reset_chunker_cache()
    fake_settings = MagicMock(chunking_strategy="char")

    with patch("app.services.chunking.get_runtime_settings", return_value=fake_settings):
        first = get_chunker()
        second = get_chunker()

    assert first is second
    _reset_chunker_cache()
