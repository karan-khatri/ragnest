from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

import app.services.reranker as reranker_module
from app.services.reranker import get_reranker
from app.services.reranker.cross_encoder import CrossEncoderReranker
from app.services.reranker.noop import NoOpReranker


def _reset_cache() -> None:
    reranker_module._cached_key = None
    reranker_module._cached_instance = None


async def test_rerank_sorts_candidates_by_predicted_score_descending() -> None:
    candidates = [
        {"id": "a", "text": "low relevance"},
        {"id": "b", "text": "high relevance"},
        {"id": "c", "text": "medium relevance"},
    ]

    fake_model = MagicMock()
    fake_model.predict.return_value = [0.1, 0.9, 0.5]

    with patch("app.services.reranker.cross_encoder.CrossEncoder", return_value=fake_model):
        reranker = CrossEncoderReranker("cross-encoder/ms-marco-MiniLM-L-6-v2")
        ranked = await reranker.rerank("some query", candidates)

    assert [c["id"] for c in ranked] == ["b", "c", "a"]
    assert [c["score"] for c in ranked] == [0.9, 0.5, 0.1]
    fake_model.predict.assert_called_once_with(
        [
            ("some query", "low relevance"),
            ("some query", "high relevance"),
            ("some query", "medium relevance"),
        ]
    )


async def test_rerank_returns_empty_list_for_no_candidates() -> None:
    fake_model = MagicMock()

    with patch("app.services.reranker.cross_encoder.CrossEncoder", return_value=fake_model):
        reranker = CrossEncoderReranker("cross-encoder/ms-marco-MiniLM-L-6-v2")
        ranked = await reranker.rerank("some query", [])

    assert ranked == []
    fake_model.predict.assert_not_called()


async def test_noop_reranker_returns_candidates_unchanged() -> None:
    candidates = [{"id": "a", "text": "x"}, {"id": "b", "text": "y"}]

    ranked = await NoOpReranker().rerank("some query", candidates)

    assert [c["id"] for c in ranked] == ["a", "b"]


async def test_noop_reranker_falls_back_to_rrf_score_for_citations() -> None:
    candidates = [{"id": "a", "text": "x", "rrf_score": 0.42}, {"id": "b", "text": "y"}]

    ranked = await NoOpReranker().rerank("some query", candidates)

    assert ranked[0]["score"] == 0.42
    assert ranked[1]["score"] == 0.0


async def test_get_reranker_returns_cross_encoder_for_default_setting() -> None:
    _reset_cache()
    fake_settings = MagicMock(
        reranker_provider="cross_encoder", reranker_model="cross-encoder/ms-marco-MiniLM-L-6-v2"
    )
    fake_model = MagicMock()

    with (
        patch("app.services.reranker.get_runtime_settings", return_value=fake_settings),
        patch("app.services.reranker.cross_encoder.CrossEncoder", return_value=fake_model),
    ):
        provider = await get_reranker()

    assert isinstance(provider, CrossEncoderReranker)
    _reset_cache()


async def test_get_reranker_returns_noop_when_configured() -> None:
    _reset_cache()
    fake_settings = MagicMock(reranker_provider=None, reranker_model=None)

    with patch("app.services.reranker.get_runtime_settings", return_value=fake_settings):
        provider = await get_reranker()

    assert isinstance(provider, NoOpReranker)
    _reset_cache()


async def test_get_reranker_raises_for_unsupported_provider() -> None:
    _reset_cache()
    fake_settings = MagicMock(reranker_provider="made-up-provider", reranker_model="unused")

    with patch("app.services.reranker.get_runtime_settings", return_value=fake_settings):
        with pytest.raises(ValueError, match="Unsupported reranker provider"):
            await get_reranker()

    _reset_cache()


async def test_get_reranker_builds_the_qwen3_reranker() -> None:
    _reset_cache()
    fake_settings = MagicMock(reranker_provider="qwen3", reranker_model="Qwen/Qwen3-Reranker-0.6B")

    with (
        patch("app.services.reranker.get_runtime_settings", return_value=fake_settings),
        patch("app.services.reranker.Qwen3Reranker") as qwen3,
    ):
        provider = await get_reranker()

    assert provider is qwen3.return_value
    qwen3.assert_called_once_with("Qwen/Qwen3-Reranker-0.6B")
    _reset_cache()


async def test_get_reranker_reuses_the_cached_instance_when_config_is_unchanged() -> None:
    _reset_cache()
    fake_settings = MagicMock(
        reranker_provider="cross_encoder", reranker_model="cross-encoder/ms-marco-MiniLM-L-6-v2"
    )
    fake_model = MagicMock()

    with (
        patch("app.services.reranker.get_runtime_settings", return_value=fake_settings),
        patch("app.services.reranker.cross_encoder.CrossEncoder", return_value=fake_model),
    ):
        first = await get_reranker()
        second = await get_reranker()

    assert first is second
    _reset_cache()
