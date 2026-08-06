from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# Never actually used as a real secret - see enforce_production_safety() below,
# which refuses to boot if this literal value survives into app_env != "development".
INSECURE_DEFAULT_JWT_SECRET = "insecure-dev-secret-change-me-in-any-real-deployment"


class Settings(BaseSettings):
    app_name: str = "RagNest"
    app_env: str = "development"
    # False by default, deliberately: Starlette's ServerErrorMiddleware shows
    # its full debug-traceback page for ANY unhandled exception whenever
    # debug=True is passed to FastAPI(...) - and it does this *before* even
    # checking whether a custom Exception handler is registered (see
    # register_exception_handlers() in core/exceptions.py), so that handler
    # is silently bypassed whenever this is True. A real deployment must
    # never run with this on - set APP_DEBUG=true locally only if you
    # specifically want browser-rendered tracebacks while developing;
    # logger.exception() already puts the full traceback in the server log
    # either way.
    app_debug: bool = False
    api_v1_prefix: str = "/api/v1"
    log_level: str = "INFO"
    log_dir: str = "logs"
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/ragnest"

    aws_endpoint_url: str = "http://localhost:4566"
    # The URL the *browser* uses to reach the S3-compatible store for
    # presigned uploads (see S3Storage.presign_post). Only differs from
    # aws_endpoint_url when the backend runs somewhere the browser can't
    # resolve, e.g. Docker's internal network - see docker-compose.yml.
    aws_public_endpoint_url: str = "http://localhost:4566"
    aws_region: str = "us-east-1"
    aws_access_key_id: str = "test"
    aws_secret_access_key: str = "test"
    s3_bucket_name: str = "ragnest-files"
    sqs_queue_name: str = "ragnest-pdf-events"

    weaviate_url: str = "http://localhost:8080"
    weaviate_grpc_port: int = 50051
    weaviate_collection_name: str = "PdfChunk"

    ollama_base_url: str = "http://localhost:11434"
    ollama_embedding_model: str = "mxbai-embed-large"

    pdf_max_upload_mb: int = 50
    chunk_size: int = 1000
    chunk_overlap: int = 200
    chunking_strategy: str = "char"  # "char" | "semantic"
    semantic_chunk_similarity_threshold: float = 0.6

    embedding_provider: str = "ollama"  # "ollama" | "sentence_transformers"
    st_embedding_model: str = "BAAI/bge-base-en-v1.5"

    reranker_provider: str = "cross_encoder"  # "cross_encoder" | "none"

    jwt_secret_key: str = INSECURE_DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 30

    llm_provider: str = "ollama"
    llm_model: str = "llama3.2"
    llm_temperature: float = 0.7
    rag_top_k: int = 5
    rag_candidate_pool_size: int = 40
    rag_reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"

    grok_api_key: str = ""
    grok_base_url: str = "https://api.x.ai/v1"

    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", case_sensitive=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()


def enforce_production_safety(settings: Settings) -> None:
    """Refuses to let the app start if it's clearly misconfigured for a real
    deployment - called once from create_app() (main.py), at import time, so
    a misconfigured container crashes immediately rather than serving
    forgeable JWTs. app_env defaults to "development" and is never set to
    anything else by any file in this repo (docker-compose.yml, .env.example)
    - a real deployment has to opt in by setting APP_ENV itself, at which
    point it must also set a real JWT_SECRET_KEY."""
    if settings.app_env != "development" and settings.jwt_secret_key == INSECURE_DEFAULT_JWT_SECRET:
        raise RuntimeError(
            "Refusing to start: APP_ENV is not 'development' but JWT_SECRET_KEY is still the "
            "insecure default. Set a real secret via the JWT_SECRET_KEY environment variable."
        )


# A curated menu for the per-conversation model picker (GET /llm-models) -
# deliberately not free text like the admin RAG-settings fields, since this
# is the everyday chat UI. Add an entry here to make a model selectable.
AVAILABLE_LLM_MODELS: list[dict[str, str]] = [
    {"provider": "ollama", "model": "llama3.2", "label": "Llama 3.2 (local, via Ollama)"},
    {"provider": "grok", "model": "grok-4", "label": "Grok 4"},
]
