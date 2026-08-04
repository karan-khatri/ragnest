from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from app.services.embeddings import EmbeddingError, get_embeddings
from app.services.embeddings.ollama import OllamaEmbeddings
from app.services.embeddings.sentence_transformer import SentenceTransformerEmbeddings


async def test_embed_returns_vector_on_success() -> None:
    embeddings = OllamaEmbeddings()
    embeddings._client.post = AsyncMock(  # type: ignore[method-assign]
        return_value=httpx.Response(200, json={"embedding": [0.1, 0.2]})
    )

    vector = await embeddings.embed("hello")

    assert vector == [0.1, 0.2]


async def test_embed_raises_embedding_error_with_ollamas_own_detail() -> None:
    embeddings = OllamaEmbeddings()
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
        embeddings = SentenceTransformerEmbeddings()
        vector = await embeddings.embed("hello")

    assert vector == [0.3, 0.4]
    fake_model.encode.assert_called_once_with("hello", convert_to_numpy=True)


def test_get_embeddings_returns_ollama_for_default_setting() -> None:
    get_embeddings.cache_clear()

    provider = get_embeddings()

    assert isinstance(provider, OllamaEmbeddings)
    get_embeddings.cache_clear()


def test_get_embeddings_returns_sentence_transformers_when_configured() -> None:
    get_embeddings.cache_clear()
    fake_settings = MagicMock(
        embedding_provider="sentence_transformers", st_embedding_model="BAAI/bge-base-en-v1.5"
    )
    fake_model = MagicMock()

    with (
        patch("app.services.embeddings.get_settings", return_value=fake_settings),
        patch("app.services.embeddings.sentence_transformer.SentenceTransformer", return_value=fake_model),
    ):
        provider = get_embeddings()

    assert isinstance(provider, SentenceTransformerEmbeddings)
    get_embeddings.cache_clear()


def test_get_embeddings_raises_for_unsupported_provider() -> None:
    get_embeddings.cache_clear()
    fake_settings = MagicMock(embedding_provider="made-up-provider")

    with (
        patch("app.services.embeddings.get_settings", return_value=fake_settings),
        pytest.raises(ValueError, match="Unsupported embedding provider"),
    ):
        get_embeddings()

    get_embeddings.cache_clear()
