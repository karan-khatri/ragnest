from __future__ import annotations

import pymupdf

from app.services.pdf_extraction import _clean, extract_pages, is_valid_pdf, page_labels


def _make_pdf(*page_texts: str) -> bytes:
    doc = pymupdf.open()
    for text in page_texts:
        doc.new_page().insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def test_is_valid_pdf_accepts_real_pdf_header() -> None:
    assert is_valid_pdf(b"%PDF-1.7\n...") is True


def test_is_valid_pdf_rejects_non_pdf_bytes() -> None:
    assert is_valid_pdf(b"\x89PNG\r\n") is False
    assert is_valid_pdf(b"plain text") is False


def test_clean_sanitizes_unpaired_surrogates() -> None:
    # A broken PDF font/CID mapping can make extraction emit unpaired UTF-16
    # surrogates, which can never be UTF-8 encoded - httpx crashes trying to
    # send them to the embedder otherwise.
    cleaned = _clean("before\ud800after")
    cleaned.encode("utf-8")  # must not raise
    assert "\ud800" not in cleaned


def test_extract_pages_numbers_pages_starting_at_one() -> None:
    pages = extract_pages(_make_pdf("page one text", "page two text"))
    assert [(p.page, p.text) for p in pages] == [(1, "page one text"), (2, "page two text")]


def test_page_labels_maps_pdf_pages_to_printed_numbers() -> None:
    doc = pymupdf.open()
    for _ in range(4):
        doc.new_page()
    # pages 1-2 roman (i, ii), then arabic restarting at 1
    doc.set_page_labels(
        [
            {"startpage": 0, "prefix": "", "style": "r", "firstpagenum": 1},
            {"startpage": 2, "prefix": "", "style": "D", "firstpagenum": 1},
        ]
    )
    data = doc.tobytes()
    doc.close()

    assert page_labels(data) == {1: "i", 2: "ii", 3: "1", 4: "2"}


def test_page_labels_is_empty_without_label_rules_or_for_a_broken_pdf() -> None:
    assert page_labels(_make_pdf("a", "b")) == {}
    assert page_labels(b"%PDF-1.4\n%%EOF") == {}
