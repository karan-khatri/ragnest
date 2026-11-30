from __future__ import annotations

import json
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from test_rag import _classify_reply, _fake_runtime

from app.services.rag import _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT, stream_chat_response
from app.services.web_search import (
    DuckDuckGoSearch,
    TavilySearch,
    WebResult,
    WebSearchError,
    format_web_context,
    get_web_search,
    should_search_web,
)


def test_should_search_web_when_nothing_was_found() -> None:
    assert should_search_web([], 0.15) is True


def test_should_search_web_when_best_match_is_weak_but_not_when_strong() -> None:
    assert should_search_web([{"score": 0.05}], 0.15) is True
    assert should_search_web([{"score": 0.9}], 0.15) is False


@pytest.mark.parametrize("value", ["", "  ", "none", "None"])
def test_an_empty_or_none_provider_turns_web_search_off(value: str) -> None:
    get_web_search.cache_clear()

    with patch("app.services.web_search.get_settings", return_value=MagicMock(web_search_provider=value)):
        assert get_web_search() is None

    get_web_search.cache_clear()


def test_missing_score_is_not_treated_as_a_weak_match() -> None:
    # No reranker ran: only the "nothing found" case may trigger.
    assert should_search_web([{"id": "a"}], 0.15) is False


def test_format_web_context_labels_the_block_as_untrusted_web_text() -> None:
    block = format_web_context([WebResult(title="T", url="https://x.test/a", content="body")])
    assert "not the user's documents" in block
    assert "[https://x.test/a] T: body" in block


async def _tavily(handler) -> TavilySearch:
    provider = TavilySearch("tvly-test")
    provider._client = httpx.AsyncClient(
        base_url="https://api.tavily.com", transport=httpx.MockTransport(handler)
    )
    return provider


async def test_tavily_returns_results_and_drops_unusable_ones() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "results": [
                    {"title": "Good", "url": "https://a.test", "content": "text"},
                    {"title": "No content", "url": "https://b.test", "content": ""},
                    {"title": "Bad url", "url": "javascript:alert(1)", "content": "x"},
                ]
            },
        )

    results = await (await _tavily(handler)).search("maven surefire", 3)
    assert [r.url for r in results] == ["https://a.test"]
    assert seen["body"]["query"] == "maven surefire"


async def test_tavily_http_error_raises_web_search_error() -> None:
    provider = await _tavily(lambda request: httpx.Response(401, json={"detail": "bad key"}))
    with pytest.raises(WebSearchError):
        await provider.search("q", 3)


async def _run_chat(top_search_results: list[dict], web_provider: MagicMock | None):
    fake_embeddings = MagicMock()
    fake_embeddings.embed_query = AsyncMock(return_value=[0.1, 0.2])
    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(return_value=top_search_results)
    fake_vector_store.bm25_search = AsyncMock(return_value=[])
    fake_reranker = MagicMock()
    fake_reranker.rerank = AsyncMock(side_effect=lambda query, candidates: candidates)
    captured: dict[str, str] = {}

    async def fake_stream(messages: list[dict[str, str]], **_kwargs: object) -> AsyncIterator[str]:
        system = messages[0]["content"]
        if system == _CLASSIFY_AND_REWRITE_SYSTEM_PROMPT:
            yield _classify_reply("general", "latest release of maven")
            return
        captured["system"] = system
        yield "answer"

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream
    runtime = _fake_runtime(enable_context_compression=False)

    with (
        patch("app.services.rag.get_embeddings", return_value=fake_embeddings),
        patch("app.services.rag_retrieval.get_vector_store", return_value=fake_vector_store),
        patch("app.services.rag.get_reranker", return_value=fake_reranker),
        patch("app.services.rag.get_llm_provider", return_value=fake_llm),
        patch("app.services.rag.get_runtime_settings", return_value=runtime),
        patch("app.services.rag.get_web_search", return_value=web_provider),
    ):
        results = [item async for item in stream_chat_response("w", "c", "latest release of maven", [])]
    return results, captured


async def test_chat_falls_back_to_the_web_when_documents_have_nothing() -> None:
    web = MagicMock()
    web.search = AsyncMock(return_value=[WebResult("Maven", "https://maven.apache.org", "Maven 4 is out")])

    results, captured = await _run_chat([], web)

    final = results[-1]
    assert [c.url for c in final.citations] == ["https://maven.apache.org"]
    assert final.citations[0].document == "Maven"
    assert "Maven 4 is out" in captured["system"]
    assert any(getattr(item, "stage", None) == "web" for item in results)


async def test_chat_does_not_search_the_web_when_documents_answer() -> None:
    web = MagicMock()
    web.search = AsyncMock()
    hits = [{"id": "1", "filename": "book.pdf", "text": "Maven info", "score": 0.9}]

    results, _ = await _run_chat(hits, web)

    web.search.assert_not_awaited()
    assert all(c.url is None for c in results[-1].citations)


async def test_chat_still_answers_when_web_search_is_disabled_or_fails() -> None:
    results, _ = await _run_chat([], None)
    assert results[-1].citations == []

    web = MagicMock()
    web.search = AsyncMock(side_effect=WebSearchError("down"))
    results, captured = await _run_chat([], web)
    assert results[-1].citations == [] and "answer" in results
    assert "Web results" not in captured["system"]


async def test_duckduckgo_maps_results_and_wraps_errors() -> None:
    class FakeDDGS:
        def __init__(self, timeout: int = 10) -> None: ...

        def text(self, query: str, max_results: int):
            return [
                {"title": "Doc", "href": "https://d.test", "body": "snippet"},
                {"title": "Empty", "href": "https://e.test", "body": ""},
            ]

    with patch("ddgs.DDGS", FakeDDGS):
        results = await DuckDuckGoSearch().search("q", 3)
    assert [(r.title, r.url) for r in results] == [("Doc", "https://d.test")]

    class Broken(FakeDDGS):
        def text(self, query: str, max_results: int):
            raise RuntimeError("rate limited")

    with patch("ddgs.DDGS", Broken), pytest.raises(WebSearchError):
        await DuckDuckGoSearch().search("q", 3)
