import asyncio
import json

import httpx
import pytest

from app.services.embeddings.base import EmbeddingError, EmbeddingProvider
from app.services.embeddings.voyage import VoyageEmbeddings


def _make(handler, **kw):
    provider = VoyageEmbeddings("voyage-4", api_key=kw.pop("api_key", "pa-test"), **kw)
    provider._client = httpx.AsyncClient(
        base_url=str(provider._client.base_url),
        headers=dict(provider._client.headers),
        transport=httpx.MockTransport(handler),
    )
    return provider


def _ok(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    data = [{"index": i, "embedding": [float(i), 1.0]} for i in range(len(body["input"]))]
    return httpx.Response(200, json={"data": data})


def test_no_key_raises(monkeypatch):
    monkeypatch.delenv("VOYAGE_API_KEY", raising=False)
    from app.core import config

    monkeypatch.setattr(config.get_settings(), "voyage_api_key", "", raising=False)
    with pytest.raises(EmbeddingError):
        VoyageEmbeddings("voyage-4")


def test_base_url_guessed_from_key_prefix():
    assert "mongodb.com" in str(VoyageEmbeddings("m", api_key="al-x")._client.base_url)
    assert "voyageai.com" in str(VoyageEmbeddings("m", api_key="pa-x")._client.base_url)
    assert "example.test" in str(
        VoyageEmbeddings("m", base_url="https://example.test/v1", api_key="al-x")._client.base_url
    )


def test_input_type_document_vs_query():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content)["input_type"])
        return _ok(request)

    async def run():
        p = _make(handler)
        await p.embed("a")
        await p.embed_query("b")
        await p.embed_documents(["c"])

    asyncio.run(run())
    assert seen == ["document", "query", "document"]


def test_embed_documents_batches_and_keeps_order():
    sizes = []

    def handler(request):
        sizes.append(len(json.loads(request.content)["input"]))
        return _ok(request)

    async def run():
        p = _make(handler)
        p._batch_tokens = 10
        return await p.embed_documents(["x" * 15] * 5)  # ~6 tokens each -> 1 per batch

    vectors = asyncio.run(run())
    assert len(vectors) == 5
    assert sizes == [1, 1, 1, 1, 1]


def test_retries_on_429(monkeypatch):
    calls = {"n": 0}

    async def no_sleep(_):
        return None

    monkeypatch.setattr("app.services.embeddings.voyage.asyncio.sleep", no_sleep)

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, json={"detail": "rate"}, headers={"retry-after": "1"})
        return _ok(request)

    vec = asyncio.run(_make(handler).embed("a"))
    assert vec == [0.0, 1.0] and calls["n"] == 2


def test_error_detail_surfaced():
    def handler(request):
        return httpx.Response(401, json={"detail": "bad key"})

    with pytest.raises(EmbeddingError, match="bad key"):
        asyncio.run(_make(handler).embed("a"))


def test_base_defaults_fall_back_to_embed():
    class Fake(EmbeddingProvider):
        async def embed(self, text):
            return [float(len(text))]

        async def close(self):
            return None

    async def run():
        f = Fake()
        return await f.embed_query("ab"), await f.embed_documents(["a", "abc"])

    q, docs = asyncio.run(run())
    assert q == [2.0] and docs == [[1.0], [3.0]]
