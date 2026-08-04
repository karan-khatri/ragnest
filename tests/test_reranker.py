from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.services.reranker import get_reranker
from app.services.reranker.cross_encoder import CrossEncoderReranker
from app.services.reranker.noop import NoOpReranker


async def test_rerank_sorts_candidates_by_predicted_score_descending() -> None:
    candidates = [
        {"id": "a", "text": "low relevance"},
        {"id": "b", "text": "high relevance"},
        {"id": "c", "text": "medium relevance"},
    ]

    fake_model = MagicMock()
    fake_model.predict.return_value = [0.1, 0.9, 0.5]

    with patch("app.services.reranker.cross_encoder.CrossEncoder", return_value=fake_model):
        reranker = CrossEncoderReranker()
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
        reranker = CrossEncoderReranker()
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


def test_get_reranker_returns_cross_encoder_for_default_setting() -> None:
    get_reranker.cache_clear()
    fake_model = MagicMock()

    with patch("app.services.reranker.cross_encoder.CrossEncoder", return_value=fake_model):
        provider = get_reranker()

    assert isinstance(provider, CrossEncoderReranker)
    get_reranker.cache_clear()


def test_get_reranker_returns_noop_when_configured() -> None:
    get_reranker.cache_clear()
    fake_settings = MagicMock(reranker_provider="none")

    with patch("app.services.reranker.get_settings", return_value=fake_settings):
        provider = get_reranker()

    assert isinstance(provider, NoOpReranker)
    get_reranker.cache_clear()


def test_get_reranker_raises_for_unsupported_provider() -> None:
    get_reranker.cache_clear()
    fake_settings = MagicMock(reranker_provider="made-up-provider")

    with (
        patch("app.services.reranker.get_settings", return_value=fake_settings),
        pytest.raises(ValueError, match="Unsupported reranker provider"),
    ):
        get_reranker()

    get_reranker.cache_clear()
