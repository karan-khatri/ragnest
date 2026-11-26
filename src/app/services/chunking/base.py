from __future__ import annotations

import bisect
from abc import ABC, abstractmethod
from dataclasses import dataclass

from app.services.pdf_extraction import PageText

_PAGE_JOIN_SEPARATOR = "\n\n"


@dataclass(frozen=True)
class Chunk:
    text: str
    page: int
    section: str | None = None
    # What actually gets embedded, when it differs from the stored text (the
    # structured chunker prepends the section path so a query matches a chunk
    # by topic as well as by wording). None = embed `text` as is.
    embed_text: str | None = None
    page_end: int | None = None
    kind: str = "text"  # "text" | "code" | "figure" for structured chunks
    # Chunks of one section share a parent_key; at answer time the whole section
    # can be pulled in around a matched chunk (see rag._expand_to_sections).
    parent_key: str | None = None
    # The page number printed on the page ("xii", "219") - differs from `page`
    # (the PDF page index). Filled in by ingestion from the PDF's page labels.
    page_label: str | None = None


class ChunkingStrategy(ABC):
    @abstractmethod
    async def chunk(self, pages: list[PageText]) -> list[Chunk]:
        """Split extracted document pages into chunks ready for embedding."""


def join_pages_with_offsets(pages: list[PageText]) -> tuple[str, list[tuple[int, int]]]:
    """Joins page texts into one string for algorithms that need to work over
    continuous text (sliding windows, heading detection spanning a page
    break), while keeping a char-offset -> page-number map so each resulting
    chunk can still be attributed to a page."""
    parts: list[str] = []
    boundaries: list[tuple[int, int]] = []
    offset = 0
    for page in pages:
        boundaries.append((offset, page.page))
        parts.append(page.text)
        offset += len(page.text) + len(_PAGE_JOIN_SEPARATOR)
    return _PAGE_JOIN_SEPARATOR.join(parts), boundaries


def page_for_offset(offset: int, boundaries: list[tuple[int, int]]) -> int:
    """Returns the page number containing the given char offset into the
    string produced by join_pages_with_offsets()."""
    index = bisect.bisect_right([b[0] for b in boundaries], offset) - 1
    index = max(index, 0)
    return boundaries[index][1]
