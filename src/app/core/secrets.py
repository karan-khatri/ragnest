from __future__ import annotations

import os

from dotenv import dotenv_values

# This app's own credentials. A provider's "API key env var" is sent to that
# provider's host URL, so these must never be resolvable through it.
_PROTECTED_NAMES = {"DATABASE_URL", "JWT_SECRET_KEY", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"}


def resolve_secret(name: str | None) -> str | None:
    """The value of the variable a model provider names as its API key: the
    process environment first, then the .env file that Settings reads (which
    pydantic-settings never copies into os.environ)."""
    if not name or name.upper() in _PROTECTED_NAMES:
        return None
    return os.environ.get(name) or dotenv_values(".env").get(name) or None
