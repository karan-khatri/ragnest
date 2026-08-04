from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

from pypdf import PdfReader

PDF_MAGIC_BYTES = b"%PDF-"


def is_valid_pdf(head_bytes: bytes) -> bool:
    return head_bytes.startswith(PDF_MAGIC_BYTES)


@dataclass(frozen=True)
class PageText:
    page: int  # 1-indexed
    text: str


def _clean(text: str) -> str:
    # Broken font/CID mappings in some PDFs make pypdf emit unpaired UTF-16
    # surrogates, which can't be UTF-8 encoded at all - httpx crashes trying
    # to send them to Ollama. Replace anything unencodable rather than crash.
    return text.encode("utf-8", errors="replace").decode("utf-8")


def extract_pages(pdf_bytes: bytes) -> list[PageText]:
    reader = PdfReader(BytesIO(pdf_bytes))
    return [
        PageText(page=index, text=_clean((page.extract_text() or "").strip()))
        for index, page in enumerate(reader.pages, start=1)
    ]
