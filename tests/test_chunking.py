from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.core.config import Settings
from app.services.chunking import get_chunker
from app.services.chunking.char import CharChunker
from app.services.chunking.semantic import SemanticChunker, _detect_sections


async def test_char_chunker_splits_with_overlap() -> None:
    settings = Settings(chunk_size=4, chunk_overlap=2)
    with patch("app.services.chunking.char.get_settings", return_value=settings):
        chunks = await CharChunker().chunk("abcdefghij")

    assert chunks == ["abcd", "cdef", "efgh", "ghij"]


async def test_char_chunker_empty_input_returns_no_chunks() -> None:
    settings = Settings(chunk_size=10, chunk_overlap=2)
    with patch("app.services.chunking.char.get_settings", return_value=settings):
        chunks = await CharChunker().chunk("   ")

    assert chunks == []


async def test_char_chunker_shorter_than_chunk_size_returns_single_chunk() -> None:
    settings = Settings(chunk_size=100, chunk_overlap=10)
    with patch("app.services.chunking.char.get_settings", return_value=settings):
        chunks = await CharChunker().chunk("short")

    assert chunks == ["short"]


def test_detect_sections_splits_on_headings() -> None:
    text = "Section 1: Alpha\nFirst sentence.\nSection 2: Beta\nSecond sentence."

    sections = _detect_sections(text)

    assert [heading for heading, _ in sections] == ["Section 1: Alpha", "Section 2: Beta"]
    assert sections[0][1] == "First sentence."
    assert sections[1][1] == "Second sentence."


def test_detect_sections_keeps_preamble_before_first_heading() -> None:
    text = "Intro line.\nSection 1: Alpha\nFirst sentence."

    sections = _detect_sections(text)

    assert sections[0] == (None, "Intro line.")
    assert sections[1] == ("Section 1: Alpha", "First sentence.")


async def test_semantic_chunker_groups_similar_sentences_and_splits_on_topic_change() -> None:
    text = (
        "Section 1: Alpha\n"
        "Alpha sentence one. Alpha sentence two.\n"
        "Section 2: Beta\n"
        "Beta sentence one."
    )

    async def fake_embed(sentence: str) -> list[float]:
        return [1.0, 0.0] if "Alpha" in sentence else [0.0, 1.0]

    fake_embeddings = MagicMock()
    fake_embeddings.embed = fake_embed
    settings = Settings(semantic_chunk_similarity_threshold=0.5, chunk_size=1000)

    with (
        patch("app.services.chunking.semantic.get_settings", return_value=settings),
        patch("app.services.chunking.semantic.get_embeddings", return_value=fake_embeddings),
    ):
        chunks = await SemanticChunker().chunk(text)

    assert len(chunks) == 2
    assert chunks[0].startswith("[Section 1: Alpha]")
    assert "Alpha sentence one." in chunks[0]
    assert "Alpha sentence two." in chunks[0]
    assert chunks[1].startswith("[Section 2: Beta]")
    assert "Beta sentence one." in chunks[1]


async def test_semantic_chunker_splits_within_a_section_on_similarity_drop() -> None:
    text = "Section 1: Mixed\nAlpha sentence one. Beta sentence one."

    async def fake_embed(sentence: str) -> list[float]:
        return [1.0, 0.0] if "Alpha" in sentence else [0.0, 1.0]

    fake_embeddings = MagicMock()
    fake_embeddings.embed = fake_embed
    settings = Settings(semantic_chunk_similarity_threshold=0.5, chunk_size=1000)

    with (
        patch("app.services.chunking.semantic.get_settings", return_value=settings),
        patch("app.services.chunking.semantic.get_embeddings", return_value=fake_embeddings),
    ):
        chunks = await SemanticChunker().chunk(text)

    assert len(chunks) == 2
    assert "Alpha sentence one." in chunks[0]
    assert "Beta sentence one." in chunks[1]


async def test_semantic_chunker_empty_input_returns_no_chunks() -> None:
    settings = Settings(semantic_chunk_similarity_threshold=0.5, chunk_size=1000)

    with (
        patch("app.services.chunking.semantic.get_settings", return_value=settings),
        patch("app.services.chunking.semantic.get_embeddings", return_value=MagicMock()),
    ):
        chunks = await SemanticChunker().chunk("   ")

    assert chunks == []


def test_get_chunker_returns_char_chunker_for_default_setting() -> None:
    get_chunker.cache_clear()

    chunker = get_chunker()

    assert isinstance(chunker, CharChunker)
    get_chunker.cache_clear()


def test_get_chunker_returns_semantic_chunker_when_configured() -> None:
    get_chunker.cache_clear()
    fake_settings = MagicMock(chunking_strategy="semantic")

    with patch("app.services.chunking.get_settings", return_value=fake_settings):
        chunker = get_chunker()

    assert isinstance(chunker, SemanticChunker)
    get_chunker.cache_clear()


def test_get_chunker_raises_for_unsupported_strategy() -> None:
    get_chunker.cache_clear()
    fake_settings = MagicMock(chunking_strategy="made-up-strategy")

    with (
        patch("app.services.chunking.get_settings", return_value=fake_settings),
        pytest.raises(ValueError, match="Unsupported chunking strategy"),
    ):
        get_chunker()

    get_chunker.cache_clear()
