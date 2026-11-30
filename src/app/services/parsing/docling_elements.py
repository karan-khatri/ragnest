"""Turns Docling's JSON output into a flat, ordered list of "elements"
(headings, text, code, list items, figures) that each know their page and the
section path (breadcrumb) they sit under. This is the step between the raw
parser output and chunking - see services/chunking/structured.py.

Docling is run offline (Colab) on slices of the PDF, so the input here is a
list of DoclingDocument dicts, one per slice, whose page numbers are already
global (page_no = page in the whole PDF)."""

from __future__ import annotations

import difflib
import io
import json
import re
import zipfile
from collections import Counter
from collections.abc import Iterator
from typing import Any

import pymupdf

_DROP_LABELS = {"page_header", "page_footer"}
_MIN_IMAGE_PX = 100  # smaller than this and without a caption = an icon, not a figure
_END_OF_UTTERANCE = "<end_of_utterance>"
_HEADING_MATCH_THRESHOLD = 0.8
_MAX_UNZIPPED_BYTES = 400 * 1024 * 1024

Element = dict[str, Any]
Outline = list[tuple[int, str, int]]  # (level, title, pdf page)


class ParsedDocumentError(ValueError):
    """The uploaded Docling output can't be used (bad zip, no JSON, wrong shape)."""


def _normalise(title: str) -> str:
    title = re.sub(r"^\d+(\.\d+)*\.?\s+", "", title)
    for quote in ("``", "''", "“", "”"):
        title = title.replace(quote, '"')
    return " ".join(title.lower().split())


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _normalise(a), _normalise(b)).ratio()


def load_docling_parts(data: bytes) -> list[dict[str, Any]]:
    """Reads the uploaded file: a .zip holding one or more Docling JSON files
    (part_*.json from the Colab notebook; image folders are ignored), or a
    single JSON. Returns the parsed documents in file-name order."""
    if data[:2] == b"PK":
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise ParsedDocumentError("The uploaded file is not a valid zip") from exc
        with archive:
            members = sorted(
                (m for m in archive.infolist() if m.filename.lower().endswith(".json") and not m.is_dir()),
                key=lambda m: m.filename,
            )
            if sum(m.file_size for m in members) > _MAX_UNZIPPED_BYTES:
                raise ParsedDocumentError("The parsed JSON is too large")
            raw = [archive.read(m) for m in members]
    else:
        raw = [data]

    parts: list[dict[str, Any]] = []
    for blob in raw:
        try:
            doc = json.loads(blob)
        except (ValueError, UnicodeDecodeError):
            continue
        if isinstance(doc, dict) and "body" in doc and "texts" in doc:
            parts.append(doc)
    if not parts:
        raise ParsedDocumentError("No Docling JSON found in the upload")
    return parts


def read_outline(pdf_bytes: bytes) -> tuple[Outline, int]:
    """The PDF's own bookmarks, used as the source of truth for the heading
    hierarchy, plus the first page of real content (after the Table of
    Contents). Returns ([], 1) for PDFs without bookmarks."""
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as pdf:
        toc = [(lvl, title, page) for lvl, title, page in pdf.get_toc(simple=True)]
    start = 1
    for i, (_, title, _) in enumerate(toc):
        if _normalise(title) in ("table of contents", "contents"):
            start = toc[i + 1][2] if i + 1 < len(toc) else 1
    toc = [e for e in toc if _normalise(e[1]) not in ("table of contents", "contents")]
    return toc, start


def _reading_order(doc: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
    def walk(node: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any]]]:
        for child in node.get("children", []):
            _, kind, idx = child["$ref"].split("/")
            item = doc[kind][int(idx)]
            if kind == "groups":
                yield from walk(item)
            elif kind in ("texts", "pictures"):
                yield kind, item

    yield from walk(doc["body"])


def _figure(doc: dict[str, Any], picture: dict[str, Any], page: int, crumb: list[str]) -> Element | None:
    caption: list[str] = []
    inner: list[str] = []
    for ref in picture.get("captions", []) + picture.get("children", []):
        if ref["$ref"].startswith("#/texts/"):
            item = doc["texts"][int(ref["$ref"].split("/")[-1])]
            (caption if item["label"] == "caption" else inner).append(item["text"].strip())
    caption = list(dict.fromkeys(caption))
    inner = list(dict.fromkeys(inner))
    meta = (picture.get("meta") or {}).get("description") or {}
    description = (meta.get("text") or "").replace(_END_OF_UTTERANCE, "").strip()
    size = (picture.get("image") or {}).get("size") or {}
    small = min(size.get("width", 999), size.get("height", 999)) < _MIN_IMAGE_PX
    if small and not caption:
        return None
    uri = (picture.get("image") or {}).get("uri") or ""
    return {
        "page": page,
        "kind": "figure",
        "text": " ".join(caption),
        "caption": " ".join(caption),
        "inner_text": "\n".join(inner),
        "description": description,
        "image_file": "/".join(str(uri).split("/")[-2:]),
        "breadcrumb": crumb,
    }


def build_elements(parts: list[dict[str, Any]], outline: Outline, start_page: int = 1) -> list[Element]:
    """Walks every part in reading order and emits elements. When the PDF has
    an outline, a Docling "section_header" only counts as a heading if it
    matches an outline entry on the same page (+-1) - that filters out the
    many false headings a layout model finds (bold labels, code comments) and
    gives each heading its true level. Without an outline, Docling's own
    header levels are used as they are."""
    used = [False] * len(outline)

    def match_heading(text: str, page: int) -> int | None:
        best, best_index = 0.0, None
        for i, (_, title, outline_page) in enumerate(outline):
            if not used[i] and abs(outline_page - page) <= 1:
                score = _similarity(title, text)
                if score > best:
                    best, best_index = score, i
        return best_index if best >= _HEADING_MATCH_THRESHOLD else None

    stack: list[tuple[int, str]] = []
    rows: list[Element] = []
    stats: Counter[str] = Counter()

    for doc in parts:
        for source, item in _reading_order(doc):
            prov = item.get("prov") or []
            if not prov:
                continue
            page = prov[0]["page_no"]
            if source == "pictures":
                if page < start_page:
                    continue
                figure = _figure(doc, item, page, [title for _, title in stack])
                if figure is None:
                    stats["small icon skipped"] += 1
                else:
                    rows.append(figure)
                continue

            label, text = item["label"], item["text"].strip()
            if label in _DROP_LABELS or not text:
                continue
            if page < start_page:
                continue

            kind = label
            if label == "section_header":
                if outline:
                    index = match_heading(text, page)
                    if index is None:
                        kind = "text"
                        stats["heading demoted"] += 1
                    else:
                        used[index] = True
                        level, title, _ = outline[index]
                        while stack and stack[-1][0] >= level:
                            stack.pop()
                        stack.append((level, title))
                        kind = "heading"
                else:
                    level = int(item.get("level") or 1)
                    while stack and stack[-1][0] >= level:
                        stack.pop()
                    stack.append((level, text))
                    kind = "heading"

            row: Element = {"page": page, "kind": kind, "text": text, "breadcrumb": [t for _, t in stack]}
            if kind == "heading":
                row["level"] = stack[-1][0]
            if kind == "code":
                row["language"] = item.get("code_language", "")
                row["orig"] = item.get("orig", "")
            rows.append(row)
    return rows
