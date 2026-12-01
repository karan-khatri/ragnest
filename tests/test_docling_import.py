from __future__ import annotations

import io
import json
import zipfile
from unittest.mock import AsyncMock, MagicMock, patch

import pymupdf
import pytest

from app.services.chunking.structured import build_structured_chunks
from app.services.ingestion import ingest_parsed_document
from app.services.parsing.docling_elements import (
    ParsedDocumentError,
    build_elements,
    load_docling_parts,
    read_outline,
)


def _text(idx: int, label: str, text: str, page: int, **extra) -> dict:
    return {"label": label, "text": text, "prov": [{"page_no": page}], **extra}


def _docling(texts: list[dict]) -> dict:
    return {
        "body": {"children": [{"$ref": f"#/texts/{i}"} for i in range(len(texts))]},
        "texts": texts,
        "groups": [],
        "pictures": [],
    }


def _pdf_with_outline() -> bytes:
    doc = pymupdf.open()
    for _ in range(3):
        doc.new_page()
    doc.set_toc([[1, "Intro", 1], [2, "Setup", 2]])
    data = doc.tobytes()
    doc.close()
    return data


def _sample_parts() -> list[dict]:
    return [
        _docling(
            [
                _text(0, "page_header", "Running header", 1),
                _text(1, "section_header", "Intro", 1),
                _text(2, "text", "This book explains testing with plenty of examples.", 1),
                _text(3, "section_header", "Setup", 2),
                _text(4, "text", "Create the project like this:", 2),
                _text(5, "code", "mvn archetype:generate", 2, code_language="Bash", orig="mvn archetype:generate"),
                _text(6, "section_header", "Bold label that is not in the outline", 2),
            ]
        )
    ]


def test_build_elements_uses_outline_for_headings_and_breadcrumbs() -> None:
    outline, start = read_outline(_pdf_with_outline())
    elements = build_elements(_sample_parts(), outline, start)

    kinds = [(e["kind"], e["text"]) for e in elements]
    assert ("heading", "Intro") in kinds and ("heading", "Setup") in kinds
    assert not any(e["text"] == "Running header" for e in elements)  # page header dropped
    # A header that is not in the outline is demoted to plain text, under its section.
    demoted = next(e for e in elements if e["text"].startswith("Bold label"))
    assert demoted["kind"] == "text"
    code = next(e for e in elements if e["kind"] == "code")
    assert code["breadcrumb"] == ["Intro", "Setup"]


def test_build_elements_without_outline_uses_docling_levels() -> None:
    parts = [
        _docling(
            [
                _text(0, "section_header", "Chapter", 1, level=1),
                _text(1, "section_header", "Part", 1, level=2),
                _text(2, "text", "Body text here.", 1),
            ]
        )
    ]
    elements = build_elements(parts, [], 1)
    assert elements[-1]["breadcrumb"] == ["Chapter", "Part"]


def test_structured_chunks_join_intro_with_code_and_carry_section() -> None:
    outline, start = read_outline(_pdf_with_outline())
    chunks = build_structured_chunks(build_elements(_sample_parts(), outline, start))

    code_chunk = next(c for c in chunks if c.kind == "code")
    assert code_chunk.text.startswith("Create the project like this:")
    assert "```\nmvn archetype:generate\n```" in code_chunk.text
    assert code_chunk.section == "Intro > Setup"
    assert code_chunk.embed_text == "Intro > Setup\n\n" + code_chunk.text
    assert code_chunk.page == 2


def test_load_docling_parts_reads_zip_and_ignores_other_files() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("part_0002.json", json.dumps(_sample_parts()[0]))
        archive.writestr("part_0001.json", json.dumps(_sample_parts()[0]))
        archive.writestr("part_0001_artifacts/image.png", b"not json")
        archive.writestr("notes.json", json.dumps({"hello": "world"}))
    assert len(load_docling_parts(buffer.getvalue())) == 2


@pytest.mark.parametrize("data", [b"PK-not-a-zip", b"{}", b"garbage"])
def test_load_docling_parts_rejects_unusable_uploads(data: bytes) -> None:
    with pytest.raises(ParsedDocumentError):
        load_docling_parts(data)


async def test_ingest_parsed_document_embeds_section_prefixed_text_and_stores() -> None:
    document = MagicMock(id="doc-1", user_id="u", workspace_id="w", conversation_id=None)
    document.original_filename = "book.pdf"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("part_0001.json", json.dumps(_sample_parts()[0]))

    embedder = MagicMock()
    embedder.embed_documents = AsyncMock(side_effect=lambda texts: [[0.1, 0.2] for _ in texts])
    store = MagicMock()
    store.upsert_chunks = AsyncMock()
    store.delete_chunks_for_document = AsyncMock()
    runtime = MagicMock(index_config_id="ic", pipeline_id="pl")

    with (
        patch("app.services.ingestion.get_embeddings", return_value=embedder),
        patch("app.services.ingestion.get_vector_store", return_value=store),
        patch("app.services.ingestion.update_status", AsyncMock()) as update_status,
        patch("app.services.ingestion.get_runtime_settings", return_value=runtime),
        patch("app.services.ingestion.discard_if_deleted", AsyncMock(return_value=False)),
    ):
        await ingest_parsed_document(document, _pdf_with_outline(), buffer.getvalue())

    embedded_inputs = embedder.embed_documents.call_args.args[0]
    assert all(text.startswith("Intro") for text in embedded_inputs)  # breadcrumb prefix is embedded
    args = store.upsert_chunks.call_args.args
    assert not args[5][0].startswith("Intro\n\n")  # but the stored text is the clean text
    assert args[8][0] == "Intro" or args[8][0] == "Intro > Setup"  # section = breadcrumb
    update_status.assert_awaited_once()


def test_structured_chunks_of_one_section_share_a_parent_key() -> None:
    outline, start = read_outline(_pdf_with_outline())
    chunks = build_structured_chunks(build_elements(_sample_parts(), outline, start))
    keys = {c.section: c.parent_key for c in chunks}
    assert all(key and key.startswith("s") for key in keys.values())
    assert len(set(keys.values())) == len(keys)  # one key per section
