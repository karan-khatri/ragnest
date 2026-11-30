"""Sources the answer used: passages are numbered, the model cites the numbers,
and the cited ones are marked."""

from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from test_rag import _classify_reply, _fake_runtime

from app.db.models import Message
from app.services import citation_markers
from app.services.rag import (
    _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT,
    _COMPRESSION_SYSTEM_PROMPT,
    _compress_context,
    _expand_to_sections,
    _number_blocks,
    citation_to_dict,
    stream_chat_response,
)
from app.services.web_search import WebResult

CHUNKS = [
    {"id": "a", "document_id": "d", "filename": "book.pdf", "page": 18, "text": "The chapters are listed here."},
    {"id": "b", "document_id": "d", "filename": "book.pdf", "page": 197, "text": "Coverage reports are HTML."},
]


@pytest.mark.parametrize(
    ("answer", "numbers"),
    [
        ("Topics are listed [1].", {1}),
        ("Both [1][3] and [2, 4].", {1, 2, 3, 4}),
        ("Nothing cited here.", set()),
        # Code is not a citation, nor is indexing into something, nor a link.
        ("Use `list[1]` or args[2], see [3](https://example.com).", set()),
        ("```java\nint x = values [5];\n```\nExplained above [2].", {2}),
        ("An unclosed block:\n```\nrow [7]", set()),
    ],
)
def test_cited_numbers(answer: str, numbers: set[int]) -> None:
    assert citation_markers.cited_numbers(answer) == numbers


def test_strip_markers_leaves_code_alone() -> None:
    answer = "Listed [1][2].\n```\nrow [3]\n```\nAlso `a[4]` and more [5, 6]."

    assert citation_markers.strip_markers(answer) == "Listed.\n```\nrow [3]\n```\nAlso `a[4]` and more."


async def test_every_chunk_behind_a_widened_section_gets_that_passage_number() -> None:
    store = MagicMock()
    store.fetch_chunks_by_parent = AsyncMock(return_value=[{"text": "whole section", "chunk_index": 0}])
    top = [
        {"id": "1", "document_id": "d", "parent_key": "s1", "text": "first"},
        {"id": "2", "document_id": "d", "text": "other"},
        {"id": "3", "document_id": "d", "parent_key": "s1", "text": "second"},
    ]
    with patch("app.services.rag.get_vector_store", return_value=store):
        blocks, chunks = _number_blocks(await _expand_to_sections(top))

    assert [(b["ref"], b["text"]) for b in blocks] == [(1, "whole section"), (2, "other")]
    assert [(c["id"], c["ref"], c["text"]) for c in chunks] == [
        ("1", 1, "first"), ("3", 1, "second"), ("2", 2, "other"),
    ]


async def test_chunks_of_a_section_too_large_to_widen_each_stay_in_the_prompt() -> None:
    """They used to be dropped from the prompt while still being listed as sources."""
    store = MagicMock()
    store.fetch_chunks_by_parent = AsyncMock(return_value=[{"text": "x" * 7000, "chunk_index": 0}])
    top = [
        {"id": "1", "document_id": "d", "parent_key": "s1", "text": "first"},
        {"id": "2", "document_id": "d", "parent_key": "s1", "text": "second"},
    ]
    with patch("app.services.rag.get_vector_store", return_value=store):
        result = await _expand_to_sections(top)

    assert [c["text"] for c in result] == ["first", "second"]
    store.fetch_chunks_by_parent.assert_awaited_once()


@pytest.mark.parametrize(
    ("compressed", "expected"),
    [
        ("[2] (b.pdf) kept", "[2] (b.pdf) kept"),
        # Without the numbers nothing could be cited: use the passages as they are.
        ("kept, but unlabelled", "[1] (a.pdf) one\n\n[2] (b.pdf) two"),
    ],
)
async def test_compression_must_keep_the_passage_numbers(compressed: str, expected: str) -> None:
    async def stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        yield compressed

    chunks = [
        {"ref": 1, "filename": "a.pdf", "text": "one"},
        {"ref": 2, "filename": "b.pdf", "text": "two"},
    ]
    with patch("app.services.rag.get_llm_provider", return_value=MagicMock(stream_generate=stream)):
        assert await _compress_context("question", chunks, _fake_runtime()) == expected


async def _ask(
    answer: str,
    history: list[Message] | None = None,
    web: list[WebResult] | None = None,
    **runtime_changes: object,
) -> tuple[list, list[list[dict[str, str]]]]:
    """Runs the pipeline over CHUNKS; returns the citations and every prompt sent."""
    prompts: list[list[dict[str, str]]] = []

    async def stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        prompts.append(messages)
        system = messages[0]["content"]
        if system == _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT:
            yield _classify_reply("general", "topics")
        elif system == _COMPRESSION_SYSTEM_PROMPT:
            yield messages[1]["content"].split("Excerpts:\n")[1]
        else:
            yield answer

    embeddings = MagicMock(embed_query=AsyncMock(return_value=[0.1]))
    store = MagicMock(search=AsyncMock(return_value=CHUNKS), bm25_search=AsyncMock(return_value=[]))
    reranker = MagicMock(rerank=AsyncMock(side_effect=lambda query, candidates: candidates))
    searcher = MagicMock(search=AsyncMock(return_value=web)) if web else None
    runtime = _fake_runtime(**runtime_changes)

    with (
        patch("app.services.rag.get_embeddings", return_value=embeddings),
        patch("app.services.rag_retrieval.get_vector_store", return_value=store),
        patch("app.services.rag.get_vector_store", return_value=store),
        patch("app.services.rag.get_reranker", return_value=reranker),
        patch("app.services.rag.get_llm_provider", return_value=MagicMock(stream_generate=stream)),
        patch("app.services.rag.get_runtime_settings", return_value=runtime),
        patch("app.services.rag.get_web_search", return_value=searcher),
        patch("app.services.rag.should_search_web", return_value=bool(web)),
    ):
        results = [item async for item in stream_chat_response("w", "c", "topics?", history or [])]

    return results[-1].citations, prompts


async def test_only_the_cited_sources_are_marked_as_used() -> None:
    citations, prompts = await _ask("The chapters are listed [1]. Made up [9].")

    assert [(c.page, c.ref, c.cited) for c in citations] == [(18, 1, True), (197, 2, False)]
    system = prompts[-1][0]["content"]
    assert "[1] (book.pdf) The chapters are listed here." in system
    assert "[2] (book.pdf) Coverage reports are HTML." in system
    assert citation_markers.INSTRUCTION in system


async def test_an_answer_without_markers_leaves_every_source_undecided() -> None:
    citations, _ = await _ask("I could not tell.")

    assert [c.cited for c in citations] == [None, None]
    assert all("cited" not in citation_to_dict(c) for c in citations)


async def test_a_custom_system_prompt_still_gets_the_citation_instruction() -> None:
    _, prompts = await _ask("Yes [1].", system_prompt="Be terse.\n{context}")

    system = prompts[-1][0]["content"]
    assert system.startswith("Be terse.")
    assert citation_markers.INSTRUCTION in system


async def test_with_citations_off_nothing_is_numbered_or_asked() -> None:
    citations, prompts = await _ask("Listed [1].", enable_citations=False)

    assert [(c.ref, c.cited) for c in citations] == [(None, None), (None, None)]
    system = prompts[-1][0]["content"]
    assert citation_markers.INSTRUCTION not in system
    assert "[book.pdf] The chapters are listed here." in system


async def test_web_results_continue_the_numbering() -> None:
    web = [WebResult(title="A page", url="https://example.com/a", content="From the web.")]

    citations, prompts = await _ask("From the web [3].", web=web)

    assert [(c.ref, c.cited, c.url) for c in citations][-1] == (3, True, "https://example.com/a")
    assert "[3] (https://example.com/a) A page: From the web." in prompts[-1][0]["content"]


async def test_earlier_answers_are_sent_without_their_old_numbers() -> None:
    history = [
        Message(id="1", conversation_id="c", role="user", content="What is [1]?", created_at=None),
        Message(id="2", conversation_id="c", role="assistant", content="It is this [4].", created_at=None),
    ]

    _, prompts = await _ask("Yes [1].", history=history)

    for prompt in (prompts[0], prompts[-1]):
        sent = [m["content"] for m in prompt]
        assert "It is this." in sent
        assert "What is [1]?" in sent  # the user's own words are left alone
