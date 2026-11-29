"""Structure-aware chunking for documents parsed by Docling (see
services/parsing/docling_elements.py). Unlike the char/semantic chunkers it
does not slice flat text: it works from typed elements, so

- a chunk never crosses a section boundary, and carries its section path
  (breadcrumb) both as the citation section and prepended to the text that is
  embedded;
- a code listing is one chunk (split only at blank lines when huge), joined
  with the sentence that introduces it - which is what lets a question in
  plain English find a code block;
- listing junk Docling mixes into code regions is repaired or removed using
  the PDF's own text layer as the reference;
- figures become chunks from their caption and description.

Sizes are estimated tokens (chars / 4)."""

from __future__ import annotations

import difflib
import logging
import re
import textwrap
from typing import Any

from app.services.chunking.base import Chunk

logger = logging.getLogger(__name__)

MAX_TEXT, MAX_CODE, MIN_TEXT, MAX_INTRO = 400, 600, 60, 200
TEXT_KINDS = {"text", "list_item", "footnote", "caption"}
STRONG_CODE = set("{}=@#\\[]")  # symbols that almost never appear in an English sentence
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

Element = dict[str, Any]


def tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def fix_indent(code: str) -> str:
    """Docling strips the indent of the first line only; if the other lines
    share a base indent, remove it so the first line lines up again."""
    lines = code.split("\n")
    rest = [line for line in lines[1:] if line.strip()]
    if len(lines) < 2 or lines[0] != lines[0].lstrip() or not rest:
        return code
    base = min(len(line) - len(line.lstrip(" ")) for line in rest)
    if base == 0:
        return code
    return "\n".join([lines[0]] + [line[base:] if line.strip() else line for line in lines[1:]])


def _not_in_orig(block: str, orig: str) -> bool:
    """No orig = no evidence = True."""
    return (not orig) or _squash(block) not in _squash(orig)


def _is_prose(block: str) -> bool:
    text = " ".join(block.split())
    count = len(text.split())
    ends_like_code = any(line.rstrip().endswith(";") for line in block.split("\n"))
    return (
        count >= 3
        and text[0].isupper()
        and not any(c in STRONG_CODE for c in text)
        and "//" not in text
        and "<" not in text
        and not ends_like_code
        and (text[-1] in ".:?!" or count >= 12)
    )


def _echoes(block: str, prev: str) -> bool:
    words, previous = _words(block), set(_words(prev))
    return (
        len(words) >= 4
        and sum(w in previous for w in words) / len(words) >= 0.8
        and not any(c in STRONG_CODE for c in block)
        and not block.rstrip().endswith(";")
    )


def _drop_repeats(tail: str, after: str) -> str:
    if not tail or not after:
        return tail
    kept = [
        s
        for s in re.split(r"(?<=[.!?:])\s+", tail.replace("\n", " "))
        if len(_words(s)) < 4 or not _echoes(s, after)
    ]
    return " ".join(kept)


def _near_copy(line: str, orig_sq: str) -> str:
    """If the line (ignoring spaces) differs from a stretch of the PDF text by
    at most 2 characters, return it with those characters corrected."""
    needle = _squash(line)
    length = len(needle)
    if length < 12:
        return line
    best, best_i = 3, -1
    for i in range(len(orig_sq) - length + 1):
        bad = 0
        for a, b in zip(needle, orig_sq[i : i + length], strict=False):
            if a != b:
                bad += 1
                if bad >= best:
                    break
        else:
            best, best_i = bad, i
            if bad == 0:
                break
    if best_i < 0 or best == 0:
        return line
    fixed: list[str] = []
    k = 0
    for ch in line:
        if ch.isspace():
            fixed.append(ch)
        else:
            fixed.append(orig_sq[best_i + k])
            k += 1
    return "".join(fixed)


class _CodeCleaner:
    """Per-document state: counts what was repaired/dropped so it can be logged."""

    def __init__(self) -> None:
        self.repairs = 0
        self.dropped_lines: list[str] = []

    def clean_lines(self, code: str, orig: str) -> str:
        """B) a code-style word not in the PDF text but very close to one that
        is was mistyped by the vision model -> repair it. C) a line that
        differs from the PDF text by 1-2 characters -> repair it. A) a line
        still not in the PDF text whose words are mostly unknown is a
        sentence, not code -> drop it."""
        if not orig.strip():
            return code
        vocab = set(_IDENT.findall(orig))
        vocab_list = sorted(vocab)
        orig_sq = _squash(orig)
        found: list[tuple[str, str]] = []

        def fix(match: re.Match[str]) -> str:
            word = match.group(0)
            if len(word) < 5 or word in vocab or not re.search(r"[A-Z0-9_]", word[1:]):
                return word
            close = difflib.get_close_matches(word, vocab_list, n=1, cutoff=0.8)
            if close:
                found.append((word, close[0]))
                return close[0]
            return word

        out: list[str] = []
        for line in code.split("\n"):
            if not line.strip():
                out.append(line)
                continue
            found.clear()
            line = _IDENT.sub(fix, line)
            if _squash(line) not in orig_sq:
                fixed = _near_copy(line, orig_sq)
                if fixed != line:
                    found.append((line.strip()[:40], fixed.strip()[:40]))
                    line = fixed
            if _squash(line) not in orig_sq:
                idents = [t for t in _IDENT.findall(line) if len(t) >= 3]
                known = sum(t in vocab for t in idents)
                if idents and known / len(idents) < 0.5 and not line.rstrip().endswith((";", "{", "}")):
                    self.dropped_lines.append(line.strip())
                    continue
            self.repairs += len(found)
            out.append(line)
        return "\n".join(out)


def _clean_code(code: str, prev: str, titles: set[str], orig: str) -> tuple[str, str]:
    """Removes what Docling put into the code region by mistake. Returns (code, trailing_prose)."""
    lines = [line for line in code.split("\n") if line.strip() not in titles]
    blocks = re.split(r"\n\s*\n", "\n".join(lines).strip("\n"))
    while len(blocks) > 1 and prev and _echoes(blocks[0], prev) and _not_in_orig(blocks[0], orig):
        blocks.pop(0)
    tail: list[str] = []
    while len(blocks) > 1 and _is_prose(blocks[-1]) and _not_in_orig(blocks[-1], orig):
        tail.insert(0, blocks.pop())
    return "\n\n".join(blocks).strip("\n"), "\n\n".join(tail)


def _split_code(code: str) -> list[str]:
    """Splits a long listing at blank lines, never in the middle of a block."""
    if tokens(code) <= MAX_CODE:
        return [code]
    parts: list[str] = []
    current = ""
    for block in code.split("\n\n"):
        if current and tokens(current + "\n\n" + block) > MAX_CODE:
            parts.append(current)
            current = block
        else:
            current = current + "\n\n" + block if current else block
    parts.append(current)
    return parts


def _join_code_items(rows: list[Element], cleaner: _CodeCleaner) -> list[Element]:
    """Docling often splits one listing in pieces: clean each piece, then join
    consecutive code items of the same section."""
    joined: list[Element] = []
    for original in rows:
        row = dict(original)
        if row["kind"] == "code":
            # Docling reads some 0 as @ (a real annotation always has a letter after @).
            row["text"] = re.sub(r"@(?![A-Za-z])", "0", row["text"])
            row["text"] = cleaner.clean_lines(row["text"], row.get("orig", ""))
            row["text"] = fix_indent(row["text"])
        if (
            row["kind"] == "code"
            and joined
            and joined[-1]["kind"] == "code"
            and joined[-1]["breadcrumb"] == row["breadcrumb"]
        ):
            joined[-1]["text"] += "\n\n" + row["text"]
            joined[-1]["orig"] = joined[-1].get("orig", "") + " " + row.get("orig", "")
            joined[-1]["pages"].append(row["page"])
        else:
            row["pages"] = [row["page"]]
            joined.append(row)
    return joined


def _group_sections(rows: list[Element]) -> list[tuple[tuple[str, ...], list[Element]]]:
    sections: list[tuple[tuple[str, ...], list[Element]]] = []
    for row in rows:
        key = tuple(row["breadcrumb"][:3])
        if not sections or sections[-1][0] != key:
            sections.append((key, []))
        sections[-1][1].append(row)
    return sections


def _chunk_section(key: tuple[str, ...], items: list[Element]) -> list[Element]:
    crumb = " > ".join(key)
    local: list[Element] = []
    buf: list[str] = []
    buf_pages: list[int] = []
    new = 0

    def add(kind: str, text: str, pages: list[int]) -> None:
        local.append(
            {
                "type": kind,
                "breadcrumb": crumb,
                "page_start": min(pages),
                "page_end": max(pages),
                "text": text,
                "tokens": tokens(text),
            }
        )

    def flush() -> None:
        nonlocal buf, buf_pages, new
        if new > 0:
            add("text", "\n\n".join(buf), buf_pages)
        buf, buf_pages, new = [], [], 0

    for index, row in enumerate(items):
        kind = row["kind"]
        if kind in TEXT_KINDS:
            buf.append(row["text"])
            buf_pages.append(row["page"])
            new += 1
            if tokens("\n\n".join(buf)) >= MAX_TEXT:
                add("text", "\n\n".join(buf), buf_pages)
                buf, buf_pages, new = buf[-1:], buf_pages[-1:], 0  # keep the last paragraph as overlap
        elif kind == "code":
            intro, intro_pages = "", []
            prev = buf[-1] if buf else ""
            code_text, tail = _clean_code(row["text"], prev, set(key), row.get("orig", ""))
            after = " ".join(x["text"] for x in items[index + 1 : index + 8] if x["kind"] in TEXT_KINDS)[:3000]
            tail = _drop_repeats(tail, after)
            if buf and tokens(buf[-1]) <= MAX_INTRO:  # the sentence leading into the listing
                intro, intro_pages = buf.pop(), [buf_pages.pop()]
                new = max(0, new - 1)
            flush()
            parts = _split_code(textwrap.dedent(code_text))
            for i, part in enumerate(parts):
                body = f"```\n{part}\n```"
                if i == 0 and intro:
                    body = intro + "\n\n" + body
                if i == len(parts) - 1 and tail:
                    body += "\n\n" + tail
                add("code", body, row["pages"] + (intro_pages if i == 0 else []))
        elif kind == "figure":
            flush()
            body = "\n\n".join(x for x in (row["caption"], row["description"], row["inner_text"]) if x)
            if not row["caption"] and not row["inner_text"] and tokens(row["description"]) < 20:
                continue  # nothing searchable in it
            if body:
                add("figure", body, [row["page"]])
    flush()

    # Tiny text chunks join their neighbour in the same section.
    merged: list[Element] = []
    for chunk in local:
        is_tiny_text = chunk["type"] == "text" and chunk["tokens"] < MIN_TEXT
        if merged and is_tiny_text and merged[-1]["type"] in ("text", "code"):
            previous = merged[-1]
            previous["text"] += "\n\n" + chunk["text"]
            previous["page_end"] = max(previous["page_end"], chunk["page_end"])
            previous["tokens"] = tokens(previous["text"])
        else:
            merged.append(chunk)
    return merged


def embedding_text(text: str, section: str | None) -> str:
    """What gets embedded for a structured chunk: its section path, then its
    text. Rebuild Index uses it to re-embed stored chunks the same way."""
    return f"{section}\n\n{text}" if section else text


def build_structured_chunks(elements: list[Element]) -> list[Chunk]:
    cleaner = _CodeCleaner()
    rows = _join_code_items(elements, cleaner)
    chunks: list[Chunk] = []
    for section_number, (key, items) in enumerate(_group_sections(rows)):
        for raw in _chunk_section(key, items):
            crumb = raw["breadcrumb"]
            chunks.append(
                Chunk(
                    text=raw["text"],
                    page=raw["page_start"],
                    section=crumb or None,
                    embed_text=embedding_text(raw["text"], crumb) if crumb else None,
                    page_end=raw["page_end"],
                    kind=raw["type"],
                    parent_key=f"s{section_number:04d}",
                )
            )
    logger.info(
        "Structured chunking: %d chunks, %d identifiers/lines repaired, %d junk lines dropped from listings",
        len(chunks),
        cleaner.repairs,
        len(cleaner.dropped_lines),
    )
    return chunks
