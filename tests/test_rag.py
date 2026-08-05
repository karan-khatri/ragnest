from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

from app.core.config import get_settings
from app.db.models import Message
from app.services.rag import (
    _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT,
    _COMPRESSION_SYSTEM_PROMPT,
    _classify_and_rewrite,
    _compress_context,
    generate_conversation_title,
    stream_chat_response,
)
from app.services.rag_retrieval import Intent


def _classify_reply(intent: str, query: str, entities: str = "") -> str:
    return f"INTENT: {intent}\nENTITIES: {entities}\nQUERY: {query}"


async def test_stream_chat_response_retrieves_context_and_streams_llm_output() -> None:
    fake_embeddings = MagicMock()
    fake_embeddings.embed = AsyncMock(return_value=[0.1, 0.2])

    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(
        return_value=[
            {"id": "chunk-1", "filename": "resume.pdf", "text": "Karan has 5 years of Python experience"}
        ]
    )
    fake_vector_store.bm25_search = AsyncMock(return_value=[])

    fake_reranker = MagicMock()
    fake_reranker.rerank = AsyncMock(side_effect=lambda query, candidates: candidates)

    async def fake_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        system_content = messages[0]["content"]
        if system_content == _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT:
            yield _classify_reply("general", "What experience does Karan have?")
            return
        if system_content == _COMPRESSION_SYSTEM_PROMPT:
            yield "[resume.pdf] Karan has 5 years of Python experience"
            return
        assert "resume.pdf" in system_content
        assert messages[-1] == {"role": "user", "content": "What experience does Karan have?"}
        yield "Karan "
        yield "has Python experience."

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    history = [
        Message(id="m1", conversation_id="c1", role="user", content="hi", created_at=None)
    ]

    with (
        patch("app.services.rag.get_embeddings", return_value=fake_embeddings),
        patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store),
        patch("app.services.rag.get_reranker", return_value=fake_reranker),
        patch("app.services.rag.get_llm_provider", return_value=fake_llm),
        patch(
            "app.services.rag.get_runtime_settings",
            return_value=MagicMock(llm_provider="ollama", llm_model="llama3.2"),
        ),
    ):
        results = [
            chunk
            async for chunk in stream_chat_response(
                "workspace-1", "conversation-1", "What experience does Karan have?", history
            )
        ]

    text_chunks = [item for item in results if isinstance(item, str)]
    result = results[-1]
    assert text_chunks == ["Karan ", "has Python experience."]
    assert not isinstance(result, str)
    assert [c.document for c in result.citations] == ["resume.pdf"]
    assert result.llm_provider == "ollama"
    assert result.llm_model == "llama3.2"

    pool_size = get_settings().rag_candidate_pool_size
    fake_embeddings.embed.assert_awaited_once_with("What experience does Karan have?")
    fake_vector_store.search.assert_awaited_once_with(
        "workspace-1", "conversation-1", [0.1, 0.2], pool_size
    )
    fake_vector_store.bm25_search.assert_awaited_once_with(
        "workspace-1", "conversation-1", "What experience does Karan have?", pool_size
    )
    fake_reranker.rerank.assert_awaited_once()


async def test_stream_chat_response_uses_rewritten_query_for_retrieval_but_original_for_generation() -> (
    None
):
    fake_embeddings = MagicMock()
    fake_embeddings.embed = AsyncMock(return_value=[0.9, 0.9])

    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(return_value=[])
    fake_vector_store.bm25_search = AsyncMock(return_value=[])

    fake_reranker = MagicMock()
    fake_reranker.rerank = AsyncMock(return_value=[])

    captured_final_messages: list[dict[str, str]] = []

    async def fake_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        system_content = messages[0]["content"]
        if system_content == _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT:
            yield _classify_reply("general", "rewritten standalone query")
            return
        if system_content == _COMPRESSION_SYSTEM_PROMPT:
            return
        captured_final_messages.extend(messages)
        yield "answer"

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with (
        patch("app.services.rag.get_embeddings", return_value=fake_embeddings),
        patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store),
        patch("app.services.rag.get_reranker", return_value=fake_reranker),
        patch("app.services.rag.get_llm_provider", return_value=fake_llm),
        patch(
            "app.services.rag.get_runtime_settings",
            return_value=MagicMock(llm_provider="ollama", llm_model="llama3.2"),
        ),
    ):
        async for _ in stream_chat_response("workspace-1", "conversation-1", "original question", []):
            pass

    fake_embeddings.embed.assert_awaited_once_with("rewritten standalone query")
    fake_vector_store.bm25_search.assert_awaited_once_with(
        "workspace-1",
        "conversation-1",
        "rewritten standalone query",
        get_settings().rag_candidate_pool_size,
    )
    assert captured_final_messages[-1] == {"role": "user", "content": "original question"}


async def test_stream_chat_response_skips_retrieval_entirely_for_translation_intent() -> None:
    fake_embeddings = MagicMock()
    fake_embeddings.embed = AsyncMock()

    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock()
    fake_vector_store.bm25_search = AsyncMock()

    fake_reranker = MagicMock()
    fake_reranker.rerank = AsyncMock()

    async def fake_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        system_content = messages[0]["content"]
        if system_content == _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT:
            yield _classify_reply("translation", "translate 'thank you' to French")
            return
        assert "translation assistant" in system_content.lower()
        yield "merci"

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with (
        patch("app.services.rag.get_embeddings", return_value=fake_embeddings),
        patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store),
        patch("app.services.rag.get_reranker", return_value=fake_reranker),
        patch("app.services.rag.get_llm_provider", return_value=fake_llm),
        patch(
            "app.services.rag.get_runtime_settings",
            return_value=MagicMock(llm_provider="ollama", llm_model="llama3.2"),
        ),
    ):
        results = [
            chunk
            async for chunk in stream_chat_response(
                "workspace-1", "conversation-1", "translate 'thank you' to French", []
            )
        ]

    assert [item for item in results if isinstance(item, str)] == ["merci"]
    assert results[-1].citations == []
    fake_embeddings.embed.assert_not_awaited()
    fake_vector_store.search.assert_not_awaited()
    fake_vector_store.bm25_search.assert_not_awaited()
    fake_reranker.rerank.assert_not_awaited()


async def test_classify_and_rewrite_falls_back_to_general_on_failure() -> None:
    async def failing_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        raise RuntimeError("llm unreachable")
        yield  # pragma: no cover - unreachable, keeps this an async generator

    fake_llm = MagicMock()
    fake_llm.stream_generate = failing_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        result = await _classify_and_rewrite("original question", [])

    assert result.query == "original question"
    assert result.intent == Intent.GENERAL
    assert result.entities == []


async def test_classify_and_rewrite_falls_back_to_general_on_unparseable_output() -> None:
    async def garbled_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        yield "not the expected format at all"

    fake_llm = MagicMock()
    fake_llm.stream_generate = garbled_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        result = await _classify_and_rewrite("original question", [])

    assert result.query == "original question"
    assert result.intent == Intent.GENERAL


async def test_classify_and_rewrite_parses_intent_and_entities() -> None:
    async def fake_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        yield _classify_reply("comparison", "compare Plan A and Plan B", entities="Plan A, Plan B")

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        result = await _classify_and_rewrite("how do Plan A and Plan B differ?", [])

    assert result.query == "compare Plan A and Plan B"
    assert result.intent == Intent.COMPARISON
    assert result.entities == ["Plan A", "Plan B"]


async def test_classify_and_rewrite_falls_back_to_general_for_unknown_intent_value() -> None:
    async def fake_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        yield _classify_reply("made-up-intent", "some query")

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        result = await _classify_and_rewrite("original question", [])

    assert result.intent == Intent.GENERAL
    assert result.query == "some query"


async def test_compress_context_falls_back_to_raw_chunks_on_failure() -> None:
    chunks = [{"filename": "a.pdf", "text": "some content"}]

    async def failing_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        raise RuntimeError("llm unreachable")
        yield  # pragma: no cover

    fake_llm = MagicMock()
    fake_llm.stream_generate = failing_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        context = await _compress_context("question", chunks)

    assert context == "[a.pdf] some content"


async def test_compress_context_falls_back_to_raw_chunks_on_empty_output() -> None:
    chunks = [{"filename": "a.pdf", "text": "some content"}]

    async def empty_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        yield ""

    fake_llm = MagicMock()
    fake_llm.stream_generate = empty_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        context = await _compress_context("question", chunks)

    assert context == "[a.pdf] some content"


async def test_compress_context_returns_empty_string_for_no_chunks() -> None:
    context = await _compress_context("question", [])
    assert context == ""


async def test_generate_conversation_title_keeps_only_the_first_sentence() -> None:
    async def fake_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        assert messages[0]["role"] == "system"
        yield '"Python experience overview. '
        yield 'This second sentence should be dropped."'

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        title = await generate_conversation_title("What experience?", "Karan has 5 years.")

    assert title == "Python experience overview."


async def test_generate_conversation_title_hard_caps_length_with_no_sentence_break() -> None:
    async def fake_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        yield "x" * 200

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        title = await generate_conversation_title("q", "a")

    assert len(title) == 120
    assert title.endswith("…")
