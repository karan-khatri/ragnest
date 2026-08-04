from __future__ import annotations

from unittest.mock import MagicMock, patch

from app.services.reranker import CrossEncoderReranker


async def test_rerank_sorts_candidates_by_predicted_score_descending() -> None:
    candidates = [
        {"id": "a", "text": "low relevance"},
        {"id": "b", "text": "high relevance"},
        {"id": "c", "text": "medium relevance"},
    ]

    fake_model = MagicMock()
    fake_model.predict.return_value = [0.1, 0.9, 0.5]

    with patch("app.services.reranker.CrossEncoder", return_value=fake_model):
        reranker = CrossEncoderReranker()
        ranked = await reranker.rerank("some query", candidates)

    assert [c["id"] for c in ranked] == ["b", "c", "a"]
    fake_model.predict.assert_called_once_with(
        [
            ("some query", "low relevance"),
            ("some query", "high relevance"),
            ("some query", "medium relevance"),
        ]
    )


async def test_rerank_returns_empty_list_for_no_candidates() -> None:
    fake_model = MagicMock()

    with patch("app.services.reranker.CrossEncoder", return_value=fake_model):
        reranker = CrossEncoderReranker()
        ranked = await reranker.rerank("some query", [])

    assert ranked == []
    fake_model.predict.assert_not_called()
