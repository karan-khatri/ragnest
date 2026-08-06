from __future__ import annotations

import pytest

from app.core.config import INSECURE_DEFAULT_JWT_SECRET, Settings, enforce_production_safety


def test_enforce_production_safety_allows_development_with_the_default_secret() -> None:
    settings = Settings(app_env="development", jwt_secret_key=INSECURE_DEFAULT_JWT_SECRET)
    enforce_production_safety(settings)


def test_enforce_production_safety_allows_a_non_development_env_with_a_real_secret() -> None:
    settings = Settings(app_env="production", jwt_secret_key="a-real-generated-secret")
    enforce_production_safety(settings)


def test_enforce_production_safety_rejects_a_non_development_env_with_the_default_secret() -> None:
    settings = Settings(app_env="production", jwt_secret_key=INSECURE_DEFAULT_JWT_SECRET)
    with pytest.raises(RuntimeError, match="insecure default"):
        enforce_production_safety(settings)
