from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "RagNest"
    app_env: str = "development"
    app_debug: bool = True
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

    jwt_secret_key: str = "insecure-dev-secret-change-me-in-any-real-deployment"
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


# A curated menu for the per-conversation model picker (GET /llm-models) -
# deliberately not free text like the admin RAG-settings fields, since this
# is the everyday chat UI. Add an entry here to make a model selectable.
AVAILABLE_LLM_MODELS: list[dict[str, str]] = [
    {"provider": "ollama", "model": "llama3.2", "label": "Llama 3.2 (local, via Ollama)"},
    {"provider": "grok", "model": "grok-4", "label": "Grok 4"},
]
