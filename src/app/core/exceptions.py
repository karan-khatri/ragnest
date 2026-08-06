import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded

from app.core.responses import error_response

logger = logging.getLogger(__name__)


class ServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        self.message = message
        self.status_code = status_code
        super().__init__(message)


def register_exception_handlers(app: FastAPI) -> None:
    # Deferred import: app.services.embeddings (a services module) importing
    # app.services.rag_settings, which imports ServiceError from *this*
    # module - a top-level import here would run before ServiceError is
    # defined below, a circular-import failure at app startup. By the time
    # this function is actually called (from create_app()), this module has
    # already finished loading, so the deferred import resolves cleanly.
    from app.services.embeddings.base import EmbeddingError

    @app.exception_handler(ServiceError)
    async def handle_service_error(_: Request, exc: ServiceError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=error_response(message=exc.message).model_dump(),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(_: Request, exc: HTTPException) -> JSONResponse:
        message = exc.detail if isinstance(exc.detail, str) else "Request failed"
        return JSONResponse(
            status_code=exc.status_code,
            content=error_response(message=message).model_dump(),
            headers=exc.headers,
        )

    @app.exception_handler(RateLimitExceeded)
    async def handle_rate_limit_exceeded(_: Request, exc: RateLimitExceeded) -> JSONResponse:
        return JSONResponse(
            status_code=429,
            content=error_response(message="Too many requests. Please try again later.").model_dump(),
        )

    @app.exception_handler(EmbeddingError)
    async def handle_embedding_error(request: Request, exc: EmbeddingError) -> JSONResponse:
        """Only the PDF worker (a background task, not an HTTP request) has
        ever caught EmbeddingError - any endpoint that calls an embedding
        provider directly and lets the error propagate (unlike the SSE chat
        stream, which already catches everything broadly around its own
        generator - see api/v1/endpoints/chat.py) would otherwise fall
        through to the generic 500 handler below with no indication the
        embedding provider itself was the problem."""
        logger.warning("Embedding provider error on %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse(
            status_code=502,
            content=error_response(
                message="The embedding service is currently unavailable. Please try again."
            ).model_dump(),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=error_response(message="Validation failed", errors=exc.errors()).model_dump(),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        """Catch-all for anything not raised as ServiceError/HTTPException -
        without this, FastAPI's debug mode (app_debug=True, the default -
        see core/config.py) renders a full Starlette traceback to the caller,
        potentially including source, local variables, and secrets in scope.
        Registering a handler for the base Exception class takes priority
        over that debug page for any unhandled error, regardless of
        app_debug's value - full detail still goes to the server log."""
        logger.exception("Unhandled exception on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content=error_response(message="Internal server error").model_dump(),
        )
