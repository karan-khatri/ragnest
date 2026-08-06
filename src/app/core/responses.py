from __future__ import annotations

from typing import Any

from app.schemas.response import APIResponse


def success_response(data: Any = None, message: str = "Success", meta: dict | None = None) -> APIResponse[Any]:
    return APIResponse.ok(data=data, message=message, meta=meta)


def error_response(
    message: str,
    errors: list[str] | list[dict[str, object]] | dict[str, object] | None = None,
    meta: dict | None = None,
) -> APIResponse[Any]:
    return APIResponse.fail(message=message, errors=errors, meta=meta)
