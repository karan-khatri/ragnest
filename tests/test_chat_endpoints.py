from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.v1.endpoints.chat import _run_pipeline
from app.main import app
from app.services.rag import ChatResult, Citation, PipelineStage
from app.services.rag_settings import create_model_provider, update_model_provider

pytestmark = pytest.mark.usefixtures("test_db")


def _register_and_login(client: TestClient, email: str, password: str = "supersecret1") -> str:
    client.post("/api/v1/auth/register", json={"email": email, "password": password})
    login_response = client.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )
    return login_response.json()["access_token"]  # type: ignore[no-any-return]


def _personal_workspace_id(client: TestClient, headers: dict[str, str]) -> str:
    response = client.get("/api/v1/workspaces", headers=headers)
    return response.json()["data"][0]["id"]  # type: ignore[no-any-return]


def test_create_list_and_get_conversation() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "chatuser@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    create_response = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    )
    assert create_response.status_code == 200
    conversation_id = create_response.json()["data"]["id"]

    list_response = client.get("/api/v1/conversations", headers=headers)
    assert list_response.status_code == 200
    assert len(list_response.json()["data"]) == 1

    detail_response = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers)
    assert detail_response.status_code == 200
    assert detail_response.json()["data"]["messages"] == []


def test_owner_can_rename_and_delete_their_conversation() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "renamer@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]["id"]

    rename_response = client.patch(
        f"/api/v1/conversations/{conversation_id}", json={"title": "Renamed"}, headers=headers
    )
    assert rename_response.status_code == 200
    assert rename_response.json()["data"]["title"] == "Renamed"

    delete_response = client.delete(f"/api/v1/conversations/{conversation_id}", headers=headers)
    assert delete_response.status_code == 200

    # Deleted conversations disappear from both list and direct lookup.
    assert conversation_id not in {
        c["id"] for c in client.get("/api/v1/conversations", headers=headers).json()["data"]
    }
    assert client.get(f"/api/v1/conversations/{conversation_id}", headers=headers).status_code == 404


def test_a_user_cannot_rename_or_delete_someone_elses_conversation() -> None:
    client = TestClient(app)
    owner_token = _register_and_login(client, "convo-owner@example.com")
    outsider_token = _register_and_login(client, "convo-outsider@example.com")
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    outsider_headers = {"Authorization": f"Bearer {outsider_token}"}
    workspace_id = _personal_workspace_id(client, owner_headers)

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=owner_headers
    ).json()["data"]["id"]

    assert (
        client.patch(
            f"/api/v1/conversations/{conversation_id}", json={"title": "Hijacked"}, headers=outsider_headers
        ).status_code
        == 404
    )
    assert (
        client.delete(f"/api/v1/conversations/{conversation_id}", headers=outsider_headers).status_code
        == 404
    )


def test_get_conversation_owned_by_another_user_returns_404() -> None:
    client = TestClient(app)
    token_a = _register_and_login(client, "user-a@example.com")
    token_b = _register_and_login(client, "user-b@example.com")
    headers_a = {"Authorization": f"Bearer {token_a}"}
    workspace_a = _personal_workspace_id(client, headers_a)

    create_response = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_a}, headers=headers_a
    )
    conversation_id = create_response.json()["data"]["id"]

    response = client.get(
        f"/api/v1/conversations/{conversation_id}",
        headers={"Authorization": f"Bearer {token_b}"},
    )
    assert response.status_code == 404


def test_send_message_streams_response_and_persists_assistant_message() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "streamuser@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]["id"]

    async def fake_stream_chat_response(
        workspace_id: str,
        conversation_id: str,
        query: str,
        history: list[object],
        llm_provider: str | None = None,
        llm_model: str | None = None,
    ) -> AsyncIterator[str]:
        yield "Hello "
        yield "world"

    with (
        patch("app.api.v1.endpoints.chat.stream_chat_response", fake_stream_chat_response),
        patch(
            "app.api.v1.endpoints.chat.generate_conversation_title",
            AsyncMock(return_value="A friendly hello"),
        ),
    ):
        response = client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={"content": "Hi there"},
            headers=headers,
        )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert 'data: "Hello "' in response.text
    assert 'data: "world"' in response.text
    assert "data: [DONE]" in response.text

    detail = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers).json()["data"]
    assert len(detail["messages"]) == 2
    assert detail["messages"][0]["role"] == "user"
    assert detail["messages"][0]["content"] == "Hi there"
    assert detail["messages"][1]["role"] == "assistant"
    assert detail["messages"][1]["content"] == "Hello world"


def test_send_message_streams_citations_event_and_persists_them() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "citeuser@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]["id"]

    async def fake_stream_chat_response(
        workspace_id: str,
        conversation_id: str,
        query: str,
        history: list[object],
        llm_provider: str | None = None,
        llm_model: str | None = None,
    ) -> AsyncIterator[str | ChatResult]:
        yield "The answer"
        yield ChatResult(
            citations=[Citation(document="policy.pdf", page=4, section="Authentication", score=0.94)],
            llm_provider="ollama",
            llm_model="llama3.2",
        )

    with (
        patch("app.api.v1.endpoints.chat.stream_chat_response", fake_stream_chat_response),
        patch(
            "app.api.v1.endpoints.chat.generate_conversation_title",
            AsyncMock(return_value="A title"),
        ),
    ):
        response = client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={"content": "What does the policy say?"},
            headers=headers,
        )

    assert response.status_code == 200
    assert "event: citations" in response.text
    assert '"document": "policy.pdf"' in response.text
    assert '"page": 4' in response.text
    assert '"score": 0.94' in response.text

    detail = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers).json()["data"]
    assistant_message = detail["messages"][1]
    assert assistant_message["citations"] == [
        {
            "document": "policy.pdf",
            "page": 4,
            "section": "Authentication",
            "score": 0.94,
            "url": None,
            "page_label": None,
            "document_id": None,
            "passage": None,
            "ref": None,
            "cited": None,
        }
    ]
    assert assistant_message["llm_provider"] == "ollama"
    assert assistant_message["llm_model"] == "llama3.2"


def test_send_message_streams_pipeline_stage_events_before_the_answer() -> None:
    """Regression test for the progress-stage SSE events: the frontend needs
    these, in order, before the first answer token - especially on slow/
    CPU-only local inference where the gap before the first token can be
    long enough that a blank UI looks broken rather than busy."""
    client = TestClient(app)
    token = _register_and_login(client, "stageuser@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]["id"]

    async def fake_stream_chat_response(
        workspace_id: str,
        conversation_id: str,
        query: str,
        history: list[object],
        llm_provider: str | None = None,
        llm_model: str | None = None,
    ) -> AsyncIterator[str | ChatResult | PipelineStage]:
        yield PipelineStage(stage="rewrite", label="Understanding your question…")
        yield PipelineStage(stage="retrieve", label="Searching your documents…")
        yield PipelineStage(stage="rerank", label="Ranking the best matches…")
        yield PipelineStage(stage="generate", label="Generating your answer…")
        yield "The answer"
        yield ChatResult(citations=[], llm_provider="ollama", llm_model="llama3.2")

    with (
        patch("app.api.v1.endpoints.chat.stream_chat_response", fake_stream_chat_response),
        patch(
            "app.api.v1.endpoints.chat.generate_conversation_title",
            AsyncMock(return_value="A title"),
        ),
    ):
        response = client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={"content": "What does the policy say?"},
            headers=headers,
        )

    assert response.status_code == 200
    stage_order = ["rewrite", "retrieve", "rerank", "generate"]
    last_index = -1
    for stage in stage_order:
        line = f'event: stage\ndata: {{"stage": "{stage}"'
        index = response.text.find(line)
        assert index != -1, f"missing stage event for {stage!r}"
        assert index > last_index, f"stage {stage!r} arrived out of order"
        last_index = index
    # Every stage event must land before the first answer chunk, not after.
    assert last_index < response.text.find('data: "The answer"')


async def test_pipeline_persists_the_full_answer_even_when_nobody_reads_the_queue() -> None:
    """Regression test for the disconnect-survival guarantee: _run_pipeline()
    must fully generate and persist the answer even if its output queue is
    never drained - simulating a client that disconnects immediately and
    never comes back to read a single byte. Before this was split into its
    own task, a disconnected client left the generator driving the pipeline
    suspended indefinitely (Starlette's StreamingResponse doesn't call
    aclose() on it, it just stops pulling), so the answer could be silently
    truncated or never saved at all."""
    client = TestClient(app)
    token = _register_and_login(client, "disconnect-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]["id"]

    async def fake_stream_chat_response(
        workspace_id: str,
        conversation_id: str,
        query: str,
        history: list[object],
        llm_provider: str | None = None,
        llm_model: str | None = None,
    ) -> AsyncIterator[str | ChatResult | PipelineStage]:
        yield PipelineStage(stage="generate", label="Generating your answer…")
        yield "The full "
        yield "answer, saved "
        yield "in full."
        yield ChatResult(citations=[], llm_provider="ollama", llm_model="llama3.2")

    # A real, never-drained queue - nothing ever calls .get() on it, exactly
    # like a client that vanished before the response stream was consumed.
    abandoned_queue: asyncio.Queue = asyncio.Queue()

    with patch("app.api.v1.endpoints.chat.stream_chat_response", fake_stream_chat_response):
        await _run_pipeline(
            conversation_id, workspace_id, "Are you there?", [], None, None, True, abandoned_queue,
        )

    # _run_pipeline() alone doesn't add the user's own message (that's
    # send_message()'s job, before it schedules this as a task) - only the
    # assistant reply this function itself persists is expected here.
    detail = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers).json()["data"]
    assert len(detail["messages"]) == 1
    assert detail["messages"][0]["content"] == "The full answer, saved in full."


def test_send_message_streams_an_error_event_when_generation_raises() -> None:
    """Regression test: a pipeline failure with zero tokens ever generated
    used to go straight from the last stage event to [DONE] with nothing in
    between - indistinguishable, on the frontend, from a real but empty
    answer. It must now surface a named event: error line before [DONE]."""
    client = TestClient(app)
    token = _register_and_login(client, "error-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]["id"]

    async def fake_stream_chat_response_raises(
        workspace_id: str,
        conversation_id: str,
        query: str,
        history: list[object],
        llm_provider: str | None = None,
        llm_model: str | None = None,
    ) -> AsyncIterator[str]:
        raise RuntimeError("the model backend is unreachable")
        yield ""  # pragma: no cover - makes this a generator, never reached

    with patch("app.api.v1.endpoints.chat.stream_chat_response", fake_stream_chat_response_raises):
        response = client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={"content": "Hello?"},
            headers=headers,
        )

    assert response.status_code == 200
    assert "event: error" in response.text
    assert "Something went wrong generating a response" in response.text
    assert "data: [DONE]" in response.text
    # Nothing was ever generated, so nothing should have been persisted.
    detail = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers).json()["data"]
    assert len(detail["messages"]) == 1  # just the user's own message


def test_send_message_streams_a_timeout_specific_error_message() -> None:
    """A timeout gets a distinct, more informative message than a generic
    failure - it's the single most likely real-world failure mode on
    CPU-only local inference, so it's worth telling the user what actually
    happened instead of a one-size-fits-all error string."""
    client = TestClient(app)
    token = _register_and_login(client, "timeout-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]["id"]

    async def fake_stream_chat_response_times_out(
        workspace_id: str,
        conversation_id: str,
        query: str,
        history: list[object],
        llm_provider: str | None = None,
        llm_model: str | None = None,
    ) -> AsyncIterator[str]:
        raise httpx.ReadTimeout("timed out")
        yield ""  # pragma: no cover - makes this a generator, never reached

    with patch("app.api.v1.endpoints.chat.stream_chat_response", fake_stream_chat_response_times_out):
        response = client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={"content": "Hello?"},
            headers=headers,
        )

    assert response.status_code == 200
    assert "event: error" in response.text
    assert "took too long to respond and timed out" in response.text


def test_owner_can_change_a_conversations_model() -> None:
    asyncio.run(create_model_provider(kind="llm", provider="grok", model_name="grok-4"))
    client = TestClient(app)
    token = _register_and_login(client, "model-switcher@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]["id"]

    response = client.patch(
        f"/api/v1/conversations/{conversation_id}",
        json={"llm_provider": "grok", "llm_model": "grok-4"},
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["data"]["llm_provider"] == "grok"
    assert response.json()["data"]["llm_model"] == "grok-4"

    # Regression: GET used to build ConversationDetail without passing
    # llm_provider/llm_model through, so a change that persisted correctly
    # (per the PATCH response above) still read back as null on refetch -
    # the model picker UI never appeared to update after a change.
    get_response = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers)
    assert get_response.status_code == 200
    assert get_response.json()["data"]["llm_provider"] == "grok"
    assert get_response.json()["data"]["llm_model"] == "grok-4"

    # Explicitly clearing back to the platform default (null, not omitted).
    clear_response = client.patch(
        f"/api/v1/conversations/{conversation_id}",
        json={"llm_provider": None, "llm_model": None},
        headers=headers,
    )
    assert clear_response.status_code == 200
    assert clear_response.json()["data"]["llm_provider"] is None
    assert clear_response.json()["data"]["llm_model"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"llm_provider": "grok", "llm_model": "unregistered-model"},
        {"llm_provider": "ollama", "llm_model": "retired"},
        {"llm_provider": "ollama"},
        {"llm_model": "llama3.2"},
    ],
)
def test_a_conversation_only_accepts_an_active_registered_model(change: dict[str, str]) -> None:
    retired = asyncio.run(create_model_provider(kind="llm", provider="ollama", model_name="retired"))
    asyncio.run(update_model_provider(retired.id, is_active=False))
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {_register_and_login(client, 'picker@example.com')}"}
    workspace_id = _personal_workspace_id(client, headers)
    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]["id"]

    response = client.patch(
        f"/api/v1/conversations/{conversation_id}", json={**change, "title": "Changed"}, headers=headers
    )

    assert response.status_code == 400
    saved = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers).json()["data"]
    assert (saved["llm_provider"], saved["llm_model"], saved["title"]) == (None, None, None)


def test_removal_from_a_workspace_ends_access_to_its_conversations() -> None:
    client = TestClient(app)
    owner = {"Authorization": f"Bearer {_register_and_login(client, 'ws-keeper@example.com')}"}
    member = {"Authorization": f"Bearer {_register_and_login(client, 'ws-leaver@example.com')}"}
    workspace_id = client.post("/api/v1/workspaces", json={"name": "Shared"}, headers=owner).json()["data"]["id"]
    member_id = client.post(
        f"/api/v1/workspaces/{workspace_id}/members", json={"email": "ws-leaver@example.com"}, headers=owner
    ).json()["data"]["user_id"]
    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=member
    ).json()["data"]["id"]
    url = f"/api/v1/conversations/{conversation_id}"

    def _listed() -> list[str]:
        return [c["id"] for c in client.get("/api/v1/conversations", headers=member).json()["data"]]

    assert _listed() == [conversation_id]
    removal = client.delete(f"/api/v1/workspaces/{workspace_id}/members/{member_id}", headers=owner)
    assert removal.status_code == 200

    assert _listed() == []
    assert client.get(url, headers=member).status_code == 404
    assert client.patch(url, json={"title": "Mine"}, headers=member).status_code == 404
    assert client.get(f"{url}/pdfs", headers=member).status_code == 404
    assert client.post(f"{url}/pdfs/presign", json={"file_names": ["x.pdf"]}, headers=member).status_code == 404
    with patch("app.api.v1.endpoints.chat.stream_chat_response") as pipeline:
        assert client.post(f"{url}/messages", json={"content": "Hello?"}, headers=member).status_code == 404
    pipeline.assert_not_called()

    # Being added back restores it: nothing was deleted.
    client.post(
        f"/api/v1/workspaces/{workspace_id}/members", json={"email": "ws-leaver@example.com"}, headers=owner
    )
    assert _listed() == [conversation_id]


async def test_get_llm_models_reflects_the_seeded_model_provider_registry() -> None:
    """Regression test: /llm-models used to read from a hardcoded
    AVAILABLE_LLM_MODELS list in core/config.py, completely disconnected
    from the ModelProvider table admins actually manage - adding a provider
    via /admin/model-providers would never make it selectable here. It now
    reads the same registry (list_model_providers(kind="llm")), so this
    checks against the real seeded rows, not a hardcoded literal."""
    from app.services.rag_settings import list_model_providers

    client = TestClient(app)
    token = _register_and_login(client, "model-lister@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    response = client.get("/api/v1/llm-models", headers=headers)
    assert response.status_code == 200
    models = response.json()["data"]

    seeded_llm_providers = await list_model_providers(kind="llm")
    assert len(models) == len(seeded_llm_providers)
    for provider in seeded_llm_providers:
        expected_label = f"{provider.model_name} ({provider.provider})"
        assert {"provider": provider.provider, "model": provider.model_name, "label": expected_label} in models


async def test_get_llm_models_includes_a_newly_created_provider_and_excludes_a_deactivated_one() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "model-lister-2@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    await create_model_provider(
        kind="llm", provider="ollama", model_name="qwen3-vl:8b", display_name="Qwen3-VL 8B"
    )
    inactive_provider = await create_model_provider(kind="llm", provider="ollama", model_name="mistral")
    await update_model_provider(inactive_provider.id, is_active=False)

    models = client.get("/api/v1/llm-models", headers=headers).json()["data"]

    assert {"provider": "ollama", "model": "qwen3-vl:8b", "label": "Qwen3-VL 8B"} in models
    assert all(m["model"] != "mistral" for m in models)


def test_first_exchange_sets_title_but_second_exchange_does_not_overwrite_it() -> None:
    client = TestClient(app)
    token = _register_and_login(client, "titleuser@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    workspace_id = _personal_workspace_id(client, headers)

    conversation_id = client.post(
        "/api/v1/conversations", json={"workspace_id": workspace_id}, headers=headers
    ).json()["data"]["id"]

    async def fake_stream_chat_response(
        workspace_id: str,
        conversation_id: str,
        query: str,
        history: list[object],
        llm_provider: str | None = None,
        llm_model: str | None = None,
    ) -> AsyncIterator[str]:
        yield "some answer"

    fake_title = AsyncMock(return_value="A one sentence summary")

    with (
        patch("app.api.v1.endpoints.chat.stream_chat_response", fake_stream_chat_response),
        patch("app.api.v1.endpoints.chat.generate_conversation_title", fake_title),
    ):
        client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={"content": "first question"},
            headers=headers,
        )
        fake_title.assert_awaited_once_with("first question", "some answer")

        client.post(
            f"/api/v1/conversations/{conversation_id}/messages",
            json={"content": "second question"},
            headers=headers,
        )
        # Still only called once - the title is set on the first exchange only.
        fake_title.assert_awaited_once()

    detail = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers).json()["data"]
    assert detail["title"] == "A one sentence summary"
