from __future__ import annotations

import json

import httpx
import pytest

from app.services.rag_settings import create_model_provider, get_runtime_settings, update_runtime_settings
from app.services.reranker import get_reranker
from app.services.reranker.base import RerankerError
from app.services.reranker.voyage import VoyageReranker


def _reranker(handler, api_key: str = "pa-test") -> VoyageReranker:
    reranker = VoyageReranker("rerank-2.5", api_key=api_key)
    reranker._client = httpx.AsyncClient(
        base_url="https://api.voyageai.com/v1", transport=httpx.MockTransport(handler)
    )
    return reranker


async def test_rerank_orders_candidates_by_relevance_and_attaches_scores() -> None:
    sent: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content), path=request.url.path)
        data = [{"index": 0, "relevance_score": 0.1}, {"index": 1, "relevance_score": 0.9}]
        return httpx.Response(200, json={"data": data})

    ranked = await _reranker(handler).rerank("q", [{"id": "a", "text": "x"}, {"id": "b", "text": "y"}])

    assert [(c["id"], c["score"]) for c in ranked] == [("b", 0.9), ("a", 0.1)]
    assert sent == {"path": "/v1/rerank", "model": "rerank-2.5", "query": "q", "documents": ["x", "y"]}


async def test_rerank_with_no_candidates_makes_no_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    assert await _reranker(handler).rerank("q", []) == []


async def test_rerank_retries_after_a_rate_limit() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, headers={"retry-after": "0.01"})
        return httpx.Response(200, json={"data": [{"index": 0, "relevance_score": 0.5}]})

    ranked = await _reranker(handler).rerank("q", [{"text": "x"}])

    assert len(calls) == 2
    assert ranked[0]["score"] == 0.5


async def test_rerank_reports_the_providers_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "bad key"})

    with pytest.raises(RerankerError, match="401.*bad key"):
        await _reranker(handler).rerank("q", [{"text": "x"}])


async def test_a_missing_key_is_reported_when_reranking_not_when_constructing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "app.services.reranker.voyage.get_settings", lambda: type("S", (), {"voyage_api_key": ""})()
    )
    reranker = VoyageReranker("rerank-2.5")

    with pytest.raises(RerankerError, match="No Voyage API key"):
        await reranker.rerank("q", [{"text": "x"}])


@pytest.mark.parametrize(
    ("api_key", "host"), [("al-test", "ai.mongodb.com"), ("pa-test", "api.voyageai.com")]
)
def test_the_default_host_follows_the_key_type(api_key: str, host: str) -> None:
    assert VoyageReranker("rerank-2.5", api_key=api_key)._client.base_url.host == host


async def test_selecting_a_voyage_reranker_passes_its_url_and_key_through(
    test_db: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RERANK_KEY", "pa-from-env")
    provider = await create_model_provider(
        kind="reranker",
        provider="Voyage",
        model_name="rerank-2.5",
        base_url="https://rerank.example.com/v1/rerank",
        secret_env_var="RERANK_KEY",
    )

    await update_runtime_settings("admin-1", reranker_provider_id=provider.id)
    reranker = await get_reranker()

    assert get_runtime_settings().reranker_api_key == "pa-from-env"
    assert isinstance(reranker, VoyageReranker)
    assert str(reranker._client.base_url) == "https://rerank.example.com/v1/"
