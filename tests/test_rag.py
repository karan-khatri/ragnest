from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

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
from app.services.rag_settings import RuntimeRagConfig


def _fake_runtime(**overrides: object) -> RuntimeRagConfig:
    defaults: dict[str, object] = {
        "pipeline_id": "pipeline-1",
        "index_config_id": "index-config-1",
        "llm_provider": "ollama",
        "llm_model": "llama3.2",
        "llm_base_url": None,
        "llm_api_key": None,
        "llm_temperature": 0.7,
        "llm_top_p": 1.0,
        "llm_max_tokens": None,
        "system_prompt": None,
        "response_format": "markdown",
        "enable_streaming": True,
        "enable_citations": True,
        "rag_top_k": 5,
        "rag_candidate_pool_size": 40,
        "rag_similarity_threshold": 0.0,
        "search_type": "auto",
        "hybrid_alpha": 0.5,
        "reranker_provider": "cross_encoder",
        "reranker_model": "cross-encoder/ms-marco-MiniLM-L-6-v2",
        "enable_query_rewrite": True,
        "rewrite_prompt": None,
        "enable_context_compression": True,
        "compression_prompt": None,
        "enable_multi_query": False,
        "multi_query_count": 3,
        "chunking_strategy": "char",
        "chunk_size": 1000,
        "chunk_overlap": 200,
        "semantic_similarity_threshold": 0.6,
        "embedding_provider": "ollama",
        "embedding_model": "mxbai-embed-large",
        "embedding_base_url": None,
    }
    defaults.update(overrides)
    return RuntimeRagConfig(**defaults)  # type: ignore[arg-type]


def _classify_reply(intent: str, query: str, entities: str = "") -> str:
    return f"INTENT: {intent}\nENTITIES: {entities}\nQUERY: {query}"


async def test_stream_chat_response_retrieves_context_and_streams_llm_output() -> None:
    fake_embeddings = MagicMock()
    fake_embeddings.embed_query = AsyncMock(return_value=[0.1, 0.2])

    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(
        return_value=[
            {"id": "chunk-1", "filename": "resume.pdf", "text": "Karan has 5 years of Python experience"}
        ]
    )
    fake_vector_store.bm25_search = AsyncMock(return_value=[])

    fake_reranker = MagicMock()
    fake_reranker.rerank = AsyncMock(side_effect=lambda query, candidates: candidates)

    async def fake_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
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
    runtime = _fake_runtime()

    with (
        patch("app.services.rag.get_embeddings", return_value=fake_embeddings),
        patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store),
        patch("app.services.rag.get_reranker", return_value=fake_reranker),
        patch("app.services.rag.get_llm_provider", return_value=fake_llm),
        patch("app.services.rag.get_runtime_settings", return_value=runtime),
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

    pool_size = runtime.rag_candidate_pool_size
    fake_embeddings.embed_query.assert_awaited_once_with("What experience does Karan have?")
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
    fake_embeddings.embed_query = AsyncMock(return_value=[0.9, 0.9])

    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(return_value=[])
    fake_vector_store.bm25_search = AsyncMock(return_value=[])

    fake_reranker = MagicMock()
    fake_reranker.rerank = AsyncMock(return_value=[])

    captured_final_messages: list[dict[str, str]] = []

    async def fake_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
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
    runtime = _fake_runtime()

    with (
        patch("app.services.rag.get_embeddings", return_value=fake_embeddings),
        patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store),
        patch("app.services.rag.get_reranker", return_value=fake_reranker),
        patch("app.services.rag.get_llm_provider", return_value=fake_llm),
        patch("app.services.rag.get_runtime_settings", return_value=runtime),
    ):
        async for _ in stream_chat_response("workspace-1", "conversation-1", "original question", []):
            pass

    fake_embeddings.embed_query.assert_awaited_once_with("rewritten standalone query")
    fake_vector_store.bm25_search.assert_awaited_once_with(
        "workspace-1",
        "conversation-1",
        "rewritten standalone query",
        runtime.rag_candidate_pool_size,
    )
    assert captured_final_messages[-1] == {"role": "user", "content": "original question"}


async def test_stream_chat_response_skips_retrieval_entirely_for_translation_intent() -> None:
    fake_embeddings = MagicMock()
    fake_embeddings.embed_query = AsyncMock()

    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock()
    fake_vector_store.bm25_search = AsyncMock()

    fake_reranker = MagicMock()
    fake_reranker.rerank = AsyncMock()

    async def fake_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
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
        patch("app.services.rag.get_runtime_settings", return_value=_fake_runtime()),
    ):
        results = [
            chunk
            async for chunk in stream_chat_response(
                "workspace-1", "conversation-1", "translate 'thank you' to French", []
            )
        ]

    assert [item for item in results if isinstance(item, str)] == ["merci"]
    assert results[-1].citations == []
    fake_embeddings.embed_query.assert_not_awaited()
    fake_vector_store.search.assert_not_awaited()
    fake_vector_store.bm25_search.assert_not_awaited()
    fake_reranker.rerank.assert_not_awaited()


async def test_classify_and_rewrite_falls_back_to_general_on_failure() -> None:
    async def failing_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        raise RuntimeError("llm unreachable")
        yield  # pragma: no cover - unreachable, keeps this an async generator

    fake_llm = MagicMock()
    fake_llm.stream_generate = failing_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        result = await _classify_and_rewrite("original question", [], _fake_runtime())

    assert result.query == "original question"
    assert result.intent == Intent.GENERAL
    assert result.entities == []


async def test_classify_and_rewrite_falls_back_to_general_on_unparseable_output() -> None:
    async def garbled_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        yield "not the expected format at all"

    fake_llm = MagicMock()
    fake_llm.stream_generate = garbled_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        result = await _classify_and_rewrite("original question", [], _fake_runtime())

    assert result.query == "original question"
    assert result.intent == Intent.GENERAL


async def test_classify_and_rewrite_parses_intent_and_entities() -> None:
    async def fake_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        yield _classify_reply("comparison", "compare Plan A and Plan B", entities="Plan A, Plan B")

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        result = await _classify_and_rewrite("how do Plan A and Plan B differ?", [], _fake_runtime())

    assert result.query == "compare Plan A and Plan B"
    assert result.intent == Intent.COMPARISON
    assert result.entities == ["Plan A", "Plan B"]


async def test_classify_and_rewrite_falls_back_to_general_for_unknown_intent_value() -> None:
    async def fake_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        yield _classify_reply("made-up-intent", "some query")

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        result = await _classify_and_rewrite("original question", [], _fake_runtime())

    assert result.intent == Intent.GENERAL
    assert result.query == "some query"


async def test_classify_and_rewrite_uses_original_query_when_rewrite_is_disabled() -> None:
    """Tension #2: disabling query rewrite doesn't skip the LLM call (intent
    classification is still load-bearing) - it only discards the rewritten
    query text."""

    async def fake_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        yield _classify_reply("comparison", "a very different rewritten query", entities="A, B")

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream
    runtime = _fake_runtime(enable_query_rewrite=False)

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        result = await _classify_and_rewrite("original question", [], runtime)

    assert result.query == "original question"
    assert result.intent == Intent.COMPARISON
    assert result.entities == ["A", "B"]


async def test_compress_context_falls_back_to_raw_chunks_on_failure() -> None:
    chunks = [{"filename": "a.pdf", "text": "some content"}]

    async def failing_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        raise RuntimeError("llm unreachable")
        yield  # pragma: no cover

    fake_llm = MagicMock()
    fake_llm.stream_generate = failing_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        context = await _compress_context("question", chunks, _fake_runtime())

    assert context == "[a.pdf] some content"


async def test_compress_context_falls_back_to_raw_chunks_on_empty_output() -> None:
    chunks = [{"filename": "a.pdf", "text": "some content"}]

    async def empty_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        yield ""

    fake_llm = MagicMock()
    fake_llm.stream_generate = empty_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        context = await _compress_context("question", chunks, _fake_runtime())

    assert context == "[a.pdf] some content"


async def test_compress_context_returns_empty_string_for_no_chunks() -> None:
    context = await _compress_context("question", [], _fake_runtime())
    assert context == ""


async def test_compress_context_uses_raw_chunks_when_compression_is_disabled() -> None:
    chunks = [{"filename": "a.pdf", "text": "some content"}]
    fake_llm = MagicMock()
    fake_llm.stream_generate = MagicMock(side_effect=AssertionError("should not be called"))

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        context = await _compress_context("question", chunks, _fake_runtime(enable_context_compression=False))

    assert context == "[a.pdf] some content"


async def test_generate_conversation_title_keeps_only_the_first_sentence() -> None:
    async def fake_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        assert messages[0]["role"] == "system"
        yield '"Python experience overview. '
        yield 'This second sentence should be dropped."'

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with (
        patch("app.services.rag.get_llm_provider", return_value=fake_llm),
        patch("app.services.rag.get_runtime_settings", return_value=_fake_runtime()),
    ):
        title = await generate_conversation_title("What experience?", "Karan has 5 years.")

    assert title == "Python experience overview."


async def test_generate_conversation_title_hard_caps_length_with_no_sentence_break() -> None:
    async def fake_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        yield "x" * 200

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with (
        patch("app.services.rag.get_llm_provider", return_value=fake_llm),
        patch("app.services.rag.get_runtime_settings", return_value=_fake_runtime()),
    ):
        title = await generate_conversation_title("q", "a")

    assert len(title) == 120
    assert title.endswith("…")


def test_join_section_drops_the_overlap_paragraph_between_chunks() -> None:
    from app.services.rag import _join_section

    chunks = [
        {"text": "one\n\ntwo\n\nthree"},
        {"text": "three\n\nfour"},
    ]
    assert _join_section(chunks) == "one\n\ntwo\n\nthree\n\nfour"


async def test_expand_to_sections_widens_once_per_section_and_skips_plain_chunks() -> None:
    from app.services.rag import _expand_to_sections

    store = MagicMock()
    store.fetch_chunks_by_parent = AsyncMock(
        return_value=[{"text": "intro", "chunk_index": 0}, {"text": "details", "chunk_index": 1}]
    )
    top = [
        {"id": "1", "document_id": "d", "parent_key": "s1", "text": "details", "score": 0.9},
        {"id": "2", "document_id": "d", "parent_key": "s1", "text": "intro", "score": 0.8},  # same section
        {"id": "3", "document_id": "d", "text": "legacy chunk"},  # no parent_key
    ]
    with patch("app.services.rag.get_vector_store", return_value=store):
        result = await _expand_to_sections(top)

    assert [c["id"] for c in result] == ["1", "3"]
    assert result[0]["text"] == "intro\n\ndetails"
    assert result[0]["score"] == 0.9  # still the best chunk's metadata
    store.fetch_chunks_by_parent.assert_awaited_once_with("d", "s1")


async def test_expand_to_sections_keeps_the_chunk_when_the_section_is_too_large_or_fetch_fails() -> None:
    from app.services.rag import _expand_to_sections

    big = MagicMock()
    big.fetch_chunks_by_parent = AsyncMock(return_value=[{"text": "x" * 7000, "chunk_index": 0}])
    chunk = {"id": "1", "document_id": "d", "parent_key": "s1", "text": "small"}
    with patch("app.services.rag.get_vector_store", return_value=big):
        assert (await _expand_to_sections([chunk]))[0]["text"] == "small"

    broken = MagicMock()
    broken.fetch_chunks_by_parent = AsyncMock(side_effect=RuntimeError("weaviate down"))
    with patch("app.services.rag.get_vector_store", return_value=broken):
        assert (await _expand_to_sections([chunk]))[0]["text"] == "small"


def test_citation_carries_the_printed_page_label() -> None:
    from app.services.rag import _build_citations, citation_to_dict

    [citation] = _build_citations(
        [{"filename": "book.pdf", "page": 238, "page_label": "219", "section": "S", "score": 0.5}]
    )
    assert citation_to_dict(citation)["page_label"] == "219"
    [plain] = _build_citations([{"filename": "a.pdf", "page": 1, "section": None, "score": 0.1}])
    assert "page_label" not in citation_to_dict(plain)


def test_citation_records_its_document_and_passage_for_the_reader() -> None:
    from app.services.rag import _build_citations, citation_to_dict

    [citation] = _build_citations(
        [{"document_id": "doc-1", "filename": "a.pdf", "page": 2, "section": None, "score": 0.5, "text": "words"}]
    )
    stored = citation_to_dict(citation)
    assert (stored["document_id"], stored["passage"]) == ("doc-1", "words")

    [bare] = _build_citations([{"filename": "a.pdf", "page": 1, "section": None, "score": 0.1}])
    assert {"document_id", "passage"}.isdisjoint(citation_to_dict(bare))


async def test_a_conversation_model_that_is_no_longer_available_falls_back_to_the_default() -> None:
    async def fake_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        if messages[0]["content"] == _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT:
            yield _classify_reply("translation", "translate hello")
            return
        yield "Bonjour"

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with (
        patch("app.services.rag.get_llm_connection", AsyncMock(return_value=None)),
        patch("app.services.rag.get_llm_provider", return_value=fake_llm) as factory,
        patch("app.services.rag.get_runtime_settings", return_value=_fake_runtime()),
        patch("app.services.rag.get_web_search", return_value=None),
    ):
        results = [
            item
            async for item in stream_chat_response(
                "workspace-1", "conversation-1", "translate hello", [], "grok", "retired-model"
            )
        ]

    assert (results[-1].llm_provider, results[-1].llm_model) == ("ollama", "llama3.2")
    factory.assert_called_with(None, None, base_url=None, api_key=None)

