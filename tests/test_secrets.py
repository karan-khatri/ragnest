from __future__ import annotations

from pathlib import Path

import pytest

from app.core.secrets import resolve_secret
from app.services.embeddings.openai_compatible import OpenAICompatibleEmbeddings
from app.services.llm.openai_compatible import OpenAICompatibleProvider


@pytest.fixture(autouse=True)
def _env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lines = ["GATEWAY_KEY=from-file", "JWT_SECRET_KEY=private"]
    (tmp_path / ".env").write_text(chr(10).join(lines), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GATEWAY_KEY", raising=False)


def test_resolve_secret_reads_the_env_file() -> None:
    assert resolve_secret("GATEWAY_KEY") == "from-file"


def test_resolve_secret_prefers_the_process_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GATEWAY_KEY", "from-process")

    assert resolve_secret("GATEWAY_KEY") == "from-process"


@pytest.mark.parametrize("name", [None, "", "MISSING_KEY", "JWT_SECRET_KEY", "jwt_secret_key"])
def test_resolve_secret_returns_none_for_unset_or_protected_names(name: str | None) -> None:
    assert resolve_secret(name) is None


@pytest.mark.parametrize("suffix", ["", "/", "/embeddings", "/embeddings/"])
def test_embeddings_host_url_may_include_the_endpoint_path(suffix: str) -> None:
    provider = OpenAICompatibleEmbeddings("m", f"https://api.example.com/v1{suffix}")

    assert str(provider._client.base_url) == "https://api.example.com/v1/"


def test_llm_host_url_may_include_the_endpoint_path() -> None:
    provider = OpenAICompatibleProvider("m", "https://api.example.com/v1/chat/completions")

    assert str(provider._client.base_url) == "https://api.example.com/v1/"
