from __future__ import annotations

import asyncio

from sentence_transformers import SentenceTransformer

from app.services.embeddings.base import EmbeddingProvider


class SentenceTransformerEmbeddings(EmbeddingProvider):
    """Local bi-encoder embeddings, no network call per request (unlike the
    Ollama provider) - only a one-time model download on first use. Switching
    between this and another embedding provider means existing documents
    must be re-ingested, since the two use different vector dimensionality."""

    def __init__(self, model: str) -> None:
        self._model_name = model
        self._model = SentenceTransformer(self._model_name)

    async def embed(self, text: str) -> list[float]:
        def _encode() -> list[float]:
            vector = self._model.encode(text, convert_to_numpy=True)
            return vector.tolist()  # type: ignore[no-any-return]

        return await asyncio.to_thread(_encode)
