from __future__ import annotations

import re

import pysbd

from app.core.config import get_settings
from app.core.logging import get_rag_pipeline_logger
from app.services.chunking.base import ChunkingStrategy
from app.services.embeddings import get_embeddings

logger = get_rag_pipeline_logger()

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


def _detect_sections(text: str) -> list[tuple[str | None, str]]:
    """Splits text into (heading, body) pairs. A None heading holds any text
    before the first detected heading. Headings with no following body text
    are dropped - there's nothing to chunk for them."""
    lines = text.split("\n")
    sections: list[tuple[str | None, list[str]]] = [(None, [])]

    for line in lines:
        stripped = line.strip()
        if stripped and _HEADING_PATTERN.match(stripped):
            sections.append((stripped, []))
        else:
            sections[-1][1].append(line)

    return [
        (heading, "\n".join(body).strip())
        for heading, body in sections
        if "\n".join(body).strip()
    ]


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


async def _semantic_group(sentences: list[str], threshold: float, max_chars: int) -> list[str]:
    """Greedily groups consecutive sentences into a chunk while they stay
    semantically similar (cosine similarity to the chunk's running-average
    embedding) and under the character cap; starts a new chunk otherwise."""
    if not sentences:
        return []

    embeddings = get_embeddings()
    chunks: list[str] = []
    current_sentences = [sentences[0]]
    current_vector = await embeddings.embed(sentences[0])
    current_len = len(sentences[0])

    for sentence in sentences[1:]:
        sentence_vector = await embeddings.embed(sentence)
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
            chunks.append(" ".join(current_sentences))
            current_sentences = [sentence]
            current_vector = sentence_vector
            current_len = len(sentence)

    chunks.append(" ".join(current_sentences))
    return chunks


class SemanticChunker(ChunkingStrategy):
    """Document -> heading detection -> section split -> sentence split ->
    semantic (embedding-similarity) grouping. Each resulting chunk is
    prefixed with its section heading, so retrieval and reranking see which
    section it came from - the actual "context aware" payoff. Depends on the
    currently configured EmbeddingProvider - see docs/DECISIONS.md for the
    re-ingestion caveat this creates when switching embedding providers."""

    def __init__(self) -> None:
        self._segmenter = pysbd.Segmenter(language="en", clean=False)

    async def chunk(self, text: str) -> list[str]:
        settings = get_settings()
        stripped = text.strip()
        if not stripped:
            return []

        sections = _detect_sections(stripped)
        logger.info("SEMANTIC CHUNKING detected %d section(s)", len(sections))

        chunks: list[str] = []
        for heading, body in sections:
            sentences: list[str] = self._segmenter.segment(body)
            grouped = await _semantic_group(
                sentences, settings.semantic_chunk_similarity_threshold, settings.chunk_size
            )
            for group in grouped:
                chunks.append(f"[{heading}]\n{group}" if heading else group)

        logger.info(
            "SEMANTIC CHUNKING produced %d chunk(s) from %d section(s)", len(chunks), len(sections)
        )
        return chunks
