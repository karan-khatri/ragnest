from __future__ import annotations

import re
from itertools import islice

import pysbd

from app.core.logging import get_rag_pipeline_logger
from app.services.chunking.base import (
    Chunk,
    ChunkingStrategy,
    join_pages_with_offsets,
    page_for_offset,
)
from app.services.embeddings import get_embeddings
from app.services.pdf_extraction import PageText
from app.services.rag_settings import get_runtime_settings

logger = get_rag_pipeline_logger()

_EMBED_BATCH_SIZE = 64

# Matches literal markdown headers ("# Title") and common non-markdown
# heading conventions PDF-extracted text actually contains - there's no real
# markdown syntax to parse from a PDF, so this is heuristic heading
# detection ("Markdown Parser" + "Heading Detection" combined), not a
# markdown-syntax parser.
_HEADING_PATTERN = re.compile(
    r"^(?:"
    r"#{1,6}\s+.+"  # markdown headers
    r"|(?:Chapter|Section|Part|Art|Article)\s+\d+[:.]?.*"  # "Section 3:", "Chapter 2"
    r"|\d+(?:\.\d+)*\s+[A-Z].{0,80}$"  # "1.2 Title Case Heading"
    r"|[A-Z][A-Z\s]{3,60}$"  # SHORT ALL-CAPS LINE
    r")"
)


def _detect_sections(text: str) -> list[tuple[str | None, str, int]]:
    """Splits text into (heading, body, body_start_offset) triples - offset is
    the char position of the section's first non-blank body line within
    `text`, used later to attribute each chunk to a page. A None heading
    holds any text before the first detected heading. Headings with no
    following body text are dropped - there's nothing to chunk for them."""
    lines = text.split("\n")
    sections: list[list] = [[None, [], None]]

    offset = 0
    for line in lines:
        stripped = line.strip()
        if stripped and _HEADING_PATTERN.match(stripped):
            sections.append([stripped, [], None])
        else:
            current = sections[-1]
            if current[2] is None and stripped:
                current[2] = offset
            current[1].append(line)
        offset += len(line) + 1  # +1 for the '\n' consumed by split("\n")

    return [
        (heading, "\n".join(body).strip(), start_offset if start_offset is not None else 0)
        for heading, body, start_offset in sections
        if "\n".join(body).strip()
    ]


def _sentence_offsets(body: str, sentences: list[str]) -> list[int]:
    """Locates each sentence's char offset within `body` via a moving cursor
    - pysbd's clean=False preserves sentences verbatim, so a sequential
    find() reliably recovers their original positions."""
    offsets: list[int] = []
    cursor = 0
    for sentence in sentences:
        index = body.find(sentence, cursor)
        if index == -1:
            index = cursor  # shouldn't happen with clean=False, but stay monotonic
        offsets.append(index)
        cursor = index + len(sentence)
    return offsets


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


async def _embed_sentences(sentences: list[str]) -> list[list[float]]:
    """In batches: one request per sentence takes minutes against a rate-limited
    API, even for a one-page document."""
    if not sentences:
        return []
    embeddings = await get_embeddings()
    vectors: list[list[float]] = []
    for start in range(0, len(sentences), _EMBED_BATCH_SIZE):
        vectors.extend(await embeddings.embed_documents(sentences[start : start + _EMBED_BATCH_SIZE]))
    return vectors


def _semantic_group(
    sentences: list[str], vectors: list[list[float]], offsets: list[int], threshold: float, max_chars: int
) -> list[tuple[str, int]]:
    """Greedily groups consecutive sentences into a chunk while they stay
    semantically similar (cosine similarity to the chunk's running-average
    embedding) and under the character cap; starts a new chunk otherwise.
    Returns each group's text paired with the char offset of its first
    sentence, so the caller can attribute the chunk to a page."""
    if not sentences:
        return []

    chunks: list[tuple[str, int]] = []
    current_sentences = [sentences[0]]
    current_offset = offsets[0]
    current_vector = vectors[0]
    current_len = len(sentences[0])

    for sentence, sentence_vector, offset in zip(sentences[1:], vectors[1:], offsets[1:], strict=True):
        similarity = _cosine_similarity(current_vector, sentence_vector)
        fits = current_len + len(sentence) + 1 <= max_chars

        if similarity >= threshold and fits:
            current_sentences.append(sentence)
            current_len += len(sentence) + 1
            count = len(current_sentences)
            current_vector = [
                (a * (count - 1) + b) / count
                for a, b in zip(current_vector, sentence_vector, strict=True)
            ]
        else:
            chunks.append((" ".join(current_sentences), current_offset))
            current_sentences = [sentence]
            current_offset = offset
            current_vector = sentence_vector
            current_len = len(sentence)

    chunks.append((" ".join(current_sentences), current_offset))
    return chunks


class SemanticChunker(ChunkingStrategy):
    """Document -> heading detection -> section split -> sentence split ->
    semantic (embedding-similarity) grouping. Each resulting chunk is
    prefixed with its section heading and tagged with its source page, so
    retrieval, reranking, and citations all see where it came from. Depends
    on the currently configured EmbeddingProvider - switching embedding
    providers means existing documents must be re-ingested to match the new
    vector space, there's no automatic migration for already-indexed data."""

    def __init__(self) -> None:
        self._segmenter = pysbd.Segmenter(language="en", clean=False)

    async def chunk(self, pages: list[PageText]) -> list[Chunk]:
        settings = get_runtime_settings()
        text, boundaries = join_pages_with_offsets(pages)
        stripped = text.strip()
        if not stripped:
            return []
        leading_trim = len(text) - len(text.lstrip())

        sections = _detect_sections(stripped)
        logger.info("SEMANTIC CHUNKING detected %d section(s)", len(sections))

        segmented: list[list[str]] = [self._segmenter.segment(body) for _, body, _ in sections]
        vectors = iter(await _embed_sentences([sentence for group in segmented for sentence in group]))

        chunks: list[Chunk] = []
        for (heading, body, body_offset), sentences in zip(sections, segmented, strict=True):
            offsets = _sentence_offsets(body, sentences)
            grouped = _semantic_group(
                sentences,
                list(islice(vectors, len(sentences))),
                offsets,
                settings.semantic_similarity_threshold,
                settings.chunk_size,
            )
            for group_text, group_offset in grouped:
                absolute_offset = leading_trim + body_offset + group_offset
                page = page_for_offset(absolute_offset, boundaries)
                chunk_text = f"[{heading}]\n{group_text}" if heading else group_text
                chunks.append(Chunk(text=chunk_text, page=page, section=heading))

        logger.info(
            "SEMANTIC CHUNKING produced %d chunk(s) from %d section(s)", len(chunks), len(sections)
        )
        return chunks
