from __future__ import annotations

from io import BytesIO

from pypdf import PdfReader

PDF_MAGIC_BYTES = b"%PDF-"


def is_valid_pdf(head_bytes: bytes) -> bool:
    return head_bytes.startswith(PDF_MAGIC_BYTES)


def extract_text(pdf_bytes: bytes) -> str:
    reader = PdfReader(BytesIO(pdf_bytes))
    pages_text = (page.extract_text() or "" for page in reader.pages)
    text = "\n".join(pages_text).strip()
    # Broken font/CID mappings in some PDFs make pypdf emit unpaired UTF-16
    # surrogates, which can't be UTF-8 encoded at all - httpx crashes trying
    # to send them to Ollama. Replace anything unencodable rather than crash.
    return text.encode("utf-8", errors="replace").decode("utf-8")
