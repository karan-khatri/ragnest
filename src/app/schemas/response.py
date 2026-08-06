from typing import Any, Generic, TypeVar

from pydantic import BaseModel

DataT = TypeVar("DataT")


class APIResponse(BaseModel, Generic[DataT]):
    success: bool
    message: str
    data: DataT | None = None
    # list[dict] covers RequestValidationError.errors() (see
    # core/exceptions.py's handle_validation_error) - pydantic's own error
    # detail shape, not a string list. Without it, every 422 response raised
    # a second, unrelated validation error trying to build this envelope.
    errors: list[str] | list[dict[str, object]] | dict[str, object] | None = None
    meta: dict | None = None

    @classmethod
    def ok(
        cls,
        data: DataT | None = None,
        message: str = "Success",
        meta: dict | None = None,
    ) -> "APIResponse[DataT]":
        return cls(success=True, message=message, data=data, meta=meta)

    @classmethod
    def fail(
        cls,
        message: str,
        errors: list[str] | list[dict[str, object]] | dict[str, object] | None = None,
        meta: dict | None = None,
    ) -> "APIResponse[Any]":
        return cls(success=False, message=message, errors=errors, meta=meta)
