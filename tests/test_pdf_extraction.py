from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.services.pdf_extraction import extract_text, is_valid_pdf


def test_is_valid_pdf_accepts_real_pdf_header() -> None:
    assert is_valid_pdf(b"%PDF-1.7\n...") is True


def test_is_valid_pdf_rejects_non_pdf_bytes() -> None:
    assert is_valid_pdf(b"\x89PNG\r\n") is False
    assert is_valid_pdf(b"plain text") is False


def test_extract_text_sanitizes_unpaired_surrogates() -> None:
    # A broken PDF font/CID mapping can make pypdf emit unpaired UTF-16
    # surrogates, which can never be UTF-8 encoded - httpx crashes trying to
    # send them to Ollama otherwise. See docs/DECISIONS.md.
    fake_page = MagicMock()
    fake_page.extract_text.return_value = "before\ud800after"
    fake_reader = MagicMock()
    fake_reader.pages = [fake_page]

    with patch("app.services.pdf_extraction.PdfReader", return_value=fake_reader):
        text = extract_text(b"irrelevant, PdfReader is mocked")

    text.encode("utf-8")  # must not raise
    assert "\ud800" not in text
