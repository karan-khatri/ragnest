from __future__ import annotations

from io import BytesIO

from pypdf import PdfReader

PDF_MAGIC_BYTES = b"%PDF-"


def is_valid_pdf(head_bytes: bytes) -> bool:
    return head_bytes.startswith(PDF_MAGIC_BYTES)


def extract_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(BytesIO(pdf_bytes))
    pages_text = (page.extract_text() or "" for page in reader.pages)
    return "\n".join(pages_text).strip()
