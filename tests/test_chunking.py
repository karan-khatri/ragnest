from __future__ import annotations

from app.services.chunking import chunk_text


def test_chunk_text_splits_with_overlap() -> None:
    text = "abcdefghij"

    chunks = chunk_text(text, chunk_size=4, overlap=2)

    assert chunks == ["abcd", "cdef", "efgh", "ghij"]


def test_chunk_text_empty_input_returns_no_chunks() -> None:
    assert chunk_text("   ", chunk_size=10, overlap=2) == []


def test_chunk_text_shorter_than_chunk_size_returns_single_chunk() -> None:
    assert chunk_text("short", chunk_size=100, overlap=10) == ["short"]
