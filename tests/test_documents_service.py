from __future__ import annotations

from app.services.documents import _sanitize_filename


def test_sanitize_filename_leaves_a_normal_name_untouched() -> None:
    assert _sanitize_filename("report.pdf") == "report.pdf"


def test_sanitize_filename_strips_path_separators() -> None:
    assert "/" not in _sanitize_filename("../../etc/passwd")
    assert "\\" not in _sanitize_filename("..\\..\\windows\\system32\\config")


def test_sanitize_filename_strips_control_characters() -> None:
    result = _sanitize_filename("report\r\nX-Injected-Header: evil.pdf")
    assert "\r" not in result
    assert "\n" not in result


def test_sanitize_filename_strips_leading_dots() -> None:
    assert not _sanitize_filename("...hidden.pdf").startswith(".")


def test_sanitize_filename_caps_length() -> None:
    result = _sanitize_filename("a" * 1000 + ".pdf")
    assert len(result) <= 255


def test_sanitize_filename_falls_back_when_nothing_survives() -> None:
    assert _sanitize_filename("") == "upload.pdf"
    assert _sanitize_filename("   ") == "upload.pdf"
    assert _sanitize_filename("...") == "upload.pdf"
