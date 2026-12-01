from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

import app.services.embeddings as embeddings_module
from app.services.embeddings import EmbeddingError, get_embeddings
from app.services.embeddings.base import EmbeddingProvider
from app.services.embeddings.ollama import OllamaEmbeddings
from app.services.embeddings.sentence_transformer import SentenceTransformerEmbeddings
from app.services.llm_calls import LoggingEmbeddingProvider
from app.services.llm_calls import _background_tasks as _llm_call_background_tasks


def _reset_cache() -> None:
    embeddings_module._cached_key = None
    embeddings_module._cached_instance = None


async def _flush_background_tasks() -> None:
    """LoggingEmbeddingProvider logs via fire-and-forget asyncio.create_task()
    - tests need this to deterministically wait for the write to land instead
    of guessing with a bare asyncio.sleep(0)."""
    pending = list(_llm_call_background_tasks)
    if pending:
        await asyncio.gather(*pending)


class _FakeEmbeddingProvider(EmbeddingProvider):
    def __init__(self, vector: list[float] | None = None, error: Exception | None = None) -> None:
        self._vector = vector
        self._error = error

    async def embed(self, text: str) -> list[float]:
        if self._error is not None:
            raise self._error
        assert self._vector is not None
        return self._vector


async def test_embed_returns_vector_on_success() -> None:
    embeddings = OllamaEmbeddings("mxbai-embed-large")
    embeddings._client.post = AsyncMock(  # type: ignore[method-assign]
        return_value=httpx.Response(200, json={"embedding": [0.1, 0.2]})
    )

    vector = await embeddings.embed("hello")

    assert vector == [0.1, 0.2]


async def test_embed_raises_embedding_error_with_ollamas_own_detail() -> None:
    embeddings = OllamaEmbeddings("mxbai-embed-large")
    embeddings._client.post = AsyncMock(  # type: ignore[method-assign]
        return_value=httpx.Response(
            500, json={"error": "the input length exceeds the context length"}
        )
    )

    with pytest.raises(EmbeddingError, match="exceeds the context length"):
        await embeddings.embed("some dense text")


async def test_sentence_transformer_embed_returns_vector() -> None:
    fake_model = MagicMock()
    fake_vector = MagicMock()
    fake_vector.tolist.return_value = [0.3, 0.4]
    fake_model.encode.return_value = fake_vector

    with patch("app.services.embeddings.sentence_transformer.SentenceTransformer", return_value=fake_model):
        embeddings = SentenceTransformerEmbeddings("BAAI/bge-base-en-v1.5")
        vector = await embeddings.embed("hello")

    assert vector == [0.3, 0.4]
    fake_model.encode.assert_called_once_with("hello", convert_to_numpy=True)


async def test_get_embeddings_returns_ollama_for_default_setting() -> None:
    _reset_cache()
    fake_settings = MagicMock(
        embedding_provider="ollama", ollama_embedding_model="mxbai-embed-large", embedding_base_url=None
    )

    with patch("app.services.embeddings.get_runtime_settings", return_value=fake_settings):
        provider = await get_embeddings()

    assert isinstance(provider, LoggingEmbeddingProvider)
    assert isinstance(provider.inner, OllamaEmbeddings)
    _reset_cache()


async def test_get_embeddings_returns_sentence_transformers_when_configured() -> None:
    _reset_cache()
    fake_settings = MagicMock(
        embedding_provider="sentence_transformers", st_embedding_model="BAAI/bge-base-en-v1.5"
    )
    fake_model = MagicMock()

    with (
        patch("app.services.embeddings.get_runtime_settings", return_value=fake_settings),
        patch("app.services.embeddings.sentence_transformer.SentenceTransformer", return_value=fake_model),
    ):
        provider = await get_embeddings()

    assert isinstance(provider, LoggingEmbeddingProvider)
    assert isinstance(provider.inner, SentenceTransformerEmbeddings)
    _reset_cache()


async def test_get_embeddings_raises_for_unsupported_provider() -> None:
    _reset_cache()
    fake_settings = MagicMock(embedding_provider="made-up-provider", embedding_base_url=None)

    with patch("app.services.embeddings.get_runtime_settings", return_value=fake_settings):
        with pytest.raises(ValueError, match="Unsupported embedding provider"):
            await get_embeddings()

    _reset_cache()


async def test_get_embeddings_reuses_the_cached_instance_when_config_is_unchanged() -> None:
    _reset_cache()
    fake_settings = MagicMock(
        embedding_provider="ollama", ollama_embedding_model="mxbai-embed-large", embedding_base_url=None
    )

    with patch("app.services.embeddings.get_runtime_settings", return_value=fake_settings):
        first = await get_embeddings()
        second = await get_embeddings()

    assert first is second
    _reset_cache()


async def test_get_embeddings_closes_the_outgoing_instance_on_a_config_change() -> None:
    """Regression test for a connection-pool leak: OllamaEmbeddings holds an
    open httpx.AsyncClient, and nothing used to call close() on the instance
    being replaced when an admin changed embedding settings."""
    _reset_cache()
    settings_a = MagicMock(
        embedding_provider="ollama", ollama_embedding_model="mxbai-embed-large", embedding_base_url=None
    )
    settings_b = MagicMock(
        embedding_provider="ollama", ollama_embedding_model="a-different-model", embedding_base_url=None
    )

    with patch("app.services.embeddings.get_runtime_settings", return_value=settings_a):
        first = await get_embeddings()
    first.close = AsyncMock()  # type: ignore[method-assign]

    with patch("app.services.embeddings.get_runtime_settings", return_value=settings_b):
        second = await get_embeddings()

    assert second is not first
    first.close.assert_awaited_once()
    _reset_cache()


async def test_logging_embedding_provider_passes_the_vector_through_unchanged(test_db: None) -> None:
    inner = _FakeEmbeddingProvider(vector=[0.1, 0.2, 0.3])
    provider = LoggingEmbeddingProvider(inner, "ollama", "mxbai-embed-large")

    vector = await provider.embed("hello world")

    assert vector == [0.1, 0.2, 0.3]


@pytest.mark.usefixtures("capture_model_text")
async def test_logging_embedding_provider_records_a_successful_call(test_db: None) -> None:
    inner = _FakeEmbeddingProvider(vector=[0.1, 0.2])
    provider = LoggingEmbeddingProvider(inner, "ollama", "mxbai-embed-large")

    await provider.embed("hello world")
    await _flush_background_tasks()

    from app.services.llm_calls import list_llm_calls

    calls = await list_llm_calls(call_type="embedding")
    assert len(calls) == 1
    assert calls[0].provider == "ollama"
    assert calls[0].model == "mxbai-embed-large"
    assert calls[0].prompt_text == "hello world"
    assert calls[0].success is True
    assert calls[0].cost_usd == 0.0


async def test_logging_embedding_provider_records_a_failed_call_and_still_raises(test_db: None) -> None:
    inner = _FakeEmbeddingProvider(error=RuntimeError("connection refused"))
    provider = LoggingEmbeddingProvider(inner, "ollama", "mxbai-embed-large")

    with pytest.raises(RuntimeError, match="connection refused"):
        await provider.embed("hello world")
    await _flush_background_tasks()

    from app.services.llm_calls import list_llm_calls

    calls = await list_llm_calls(call_type="embedding")
    assert len(calls) == 1
    assert calls[0].success is False
    assert calls[0].error_message == "connection refused"
