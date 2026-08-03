from __future__ import annotations

from app.services.pdf_extraction import is_valid_pdf


def test_is_valid_pdf_accepts_real_pdf_header() -> None:
    assert is_valid_pdf(b"%PDF-1.7\n...") is True


def test_is_valid_pdf_rejects_non_pdf_bytes() -> None:
    assert is_valid_pdf(b"\x89PNG\r\n") is False
    assert is_valid_pdf(b"plain text") is False
