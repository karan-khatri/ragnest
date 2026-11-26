from __future__ import annotations

from dataclasses import dataclass

import pymupdf

PDF_MAGIC_BYTES = b"%PDF-"


def is_valid_pdf(head_bytes: bytes) -> bool:
    return head_bytes.startswith(PDF_MAGIC_BYTES)


@dataclass(frozen=True)
class PageText:
    page: int  # 1-indexed
    text: str


def _clean(text: str) -> str:
    # Broken font/CID mappings in some PDFs can make extraction emit unpaired UTF-16
    # surrogates, which can't be UTF-8 encoded at all - httpx crashes trying
    # to send them to Ollama. Replace anything unencodable rather than crash.
    return text.encode("utf-8", errors="replace").decode("utf-8")


def extract_pages(pdf_bytes: bytes) -> list[PageText]:
    """Fast fallback parser: plain text per page with PyMuPDF (no structure -
    headings, code and tables come from the Docling path instead). sort=True
    returns blocks in reading order, which matters for multi-column pages."""
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        return [
            PageText(page=index, text=_clean(page.get_text("text", sort=True).strip()))
            for index, page in enumerate(doc, start=1)
        ]
