from __future__ import annotations

from app.core.config import get_settings


def test_the_test_run_cannot_reach_real_services() -> None:
    """A forgotten mock once dropped a developer's real search index. conftest.py
    points every service somewhere that refuses connections."""
    settings = get_settings()

    for url in (
        settings.database_url,
        settings.weaviate_url,
        settings.aws_endpoint_url,
        settings.ollama_base_url,
    ):
        assert "127.0.0.1:1" in url
    assert settings.weaviate_collection_name == "TestOnlyChunk"
