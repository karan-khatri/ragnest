from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock, patch

from app.db.models import Message
from app.services.rag import generate_conversation_title, stream_chat_response


async def test_stream_chat_response_retrieves_context_and_streams_llm_output() -> None:
    fake_embeddings = MagicMock()
    fake_embeddings.embed = AsyncMock(return_value=[0.1, 0.2])

    fake_vector_store = MagicMock()
    fake_vector_store.search = AsyncMock(
        return_value=[{"filename": "resume.pdf", "text": "Karan has 5 years of Python experience"}]
    )

    async def fake_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        assert messages[0]["role"] == "system"
        assert "resume.pdf" in messages[0]["content"]
        assert messages[-1] == {"role": "user", "content": "What experience does Karan have?"}
        yield "Karan "
        yield "has Python experience."

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    history = [
        Message(id="m1", conversation_id="c1", role="user", content="hi", created_at=None)
    ]

    with (
        patch("app.services.rag.get_embeddings", return_value=fake_embeddings),
        patch("app.services.rag.get_vector_store", return_value=fake_vector_store),
        patch("app.services.rag.get_llm_provider", return_value=fake_llm),
    ):
        chunks = [
            chunk
            async for chunk in stream_chat_response(
                "workspace-1", "conversation-1", "What experience does Karan have?", history
            )
        ]

    assert chunks == ["Karan ", "has Python experience."]
    fake_embeddings.embed.assert_awaited_once_with("What experience does Karan have?")
    fake_vector_store.search.assert_awaited_once_with("workspace-1", "conversation-1", [0.1, 0.2], 5)


async def test_generate_conversation_title_keeps_only_the_first_sentence() -> None:
    async def fake_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        assert messages[0]["role"] == "system"
        yield '"Python experience overview. '
        yield 'This second sentence should be dropped."'

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        title = await generate_conversation_title("What experience?", "Karan has 5 years.")

    assert title == "Python experience overview."


async def test_generate_conversation_title_hard_caps_length_with_no_sentence_break() -> None:
    async def fake_stream(messages: list[dict[str, str]]) -> AsyncIterator[str]:
        yield "x" * 200

    fake_llm = MagicMock()
    fake_llm.stream_generate = fake_stream

    with patch("app.services.rag.get_llm_provider", return_value=fake_llm):
        title = await generate_conversation_title("q", "a")

    assert len(title) == 120
    assert title.endswith("…")
