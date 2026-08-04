from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.services.pdf_extraction import extract_pages, is_valid_pdf


def test_is_valid_pdf_accepts_real_pdf_header() -> None:
    assert is_valid_pdf(b"%PDF-1.7\n...") is True


def test_is_valid_pdf_rejects_non_pdf_bytes() -> None:
    assert is_valid_pdf(b"\x89PNG\r\n") is False
    assert is_valid_pdf(b"plain text") is False


def test_extract_pages_sanitizes_unpaired_surrogates() -> None:
    # A broken PDF font/CID mapping can make pypdf emit unpaired UTF-16
    # surrogates, which can never be UTF-8 encoded - httpx crashes trying to
    # send them to Ollama otherwise. See docs/DECISIONS.md.
    fake_page = MagicMock()
    fake_page.extract_text.return_value = "before\ud800after"
    fake_reader = MagicMock()
    fake_reader.pages = [fake_page]

    with patch("app.services.pdf_extraction.PdfReader", return_value=fake_reader):
        pages = extract_pages(b"irrelevant, PdfReader is mocked")

    assert len(pages) == 1
    pages[0].text.encode("utf-8")  # must not raise
    assert "\ud800" not in pages[0].text


def test_extract_pages_numbers_pages_starting_at_one() -> None:
    fake_page_1 = MagicMock()
    fake_page_1.extract_text.return_value = "page one text"
    fake_page_2 = MagicMock()
    fake_page_2.extract_text.return_value = "page two text"
    fake_reader = MagicMock()
    fake_reader.pages = [fake_page_1, fake_page_2]

    with patch("app.services.pdf_extraction.PdfReader", return_value=fake_reader):
        pages = extract_pages(b"irrelevant, PdfReader is mocked")

    assert [(p.page, p.text) for p in pages] == [(1, "page one text"), (2, "page two text")]
