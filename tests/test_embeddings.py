from __future__ import annotations

from unittest.mock import AsyncMock

import httpx
import pytest

from app.services.embeddings import EmbeddingError, OllamaEmbeddings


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
