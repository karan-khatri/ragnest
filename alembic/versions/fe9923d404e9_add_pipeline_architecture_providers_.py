"""add pipeline architecture (providers, configs, pipelines, knowledge bases, assistants)

Revision ID: fe9923d404e9
Revises: f0c0d32f30c5
Create Date: 2026-08-06 15:57:35.307457

"""

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from sqlalchemy.sql import column, table

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "fe9923d404e9"
down_revision: str | Sequence[str] | None = "f0c0d32f30c5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "model_providers",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("provider", sa.String(length=50), nullable=False),
        sa.Column("model_name", sa.String(length=255), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=True),
        sa.Column("base_url", sa.String(length=512), nullable=True),
        sa.Column("config", sa.JSON(), nullable=True),
        sa.Column("secret_env_var", sa.String(length=100), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('llm', 'embedding', 'reranker')", name="ck_model_provider_kind"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_model_providers_kind"), "model_providers", ["kind"], unique=False)
    op.create_table(
        "index_configs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=True),
        sa.Column("chunking_strategy", sa.String(length=20), nullable=False),
        sa.Column("chunk_size", sa.Integer(), nullable=False),
        sa.Column("chunk_overlap", sa.Integer(), nullable=False),
        sa.Column("semantic_similarity_threshold", sa.Float(), nullable=False),
        sa.Column("embedding_provider_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.CheckConstraint("chunking_strategy IN ('char', 'semantic')", name="ck_index_config_chunking"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["embedding_provider_id"], ["model_providers.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_index_configs_embedding_provider_id"), "index_configs", ["embedding_provider_id"], unique=False
    )
    op.create_table(
        "knowledge_bases",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_knowledge_bases_workspace_id"), "knowledge_bases", ["workspace_id"], unique=False)
    op.create_table(
        "prompt_collections",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_prompt_collections_workspace_id"), "prompt_collections", ["workspace_id"], unique=False
    )
    op.create_table(
        "prompt_templates",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("collection_id", sa.String(length=36), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.CheckConstraint(
            "role IN ('system', 'rewrite', 'compression', 'classification', 'citation')",
            name="ck_prompt_template_role",
        ),
        sa.ForeignKeyConstraint(["collection_id"], ["prompt_collections.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_prompt_templates_collection_id"), "prompt_templates", ["collection_id"], unique=False)
    op.create_table(
        "generation_configs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=True),
        sa.Column("llm_provider_id", sa.String(length=36), nullable=False),
        sa.Column("temperature", sa.Float(), nullable=False),
        sa.Column("top_p", sa.Float(), nullable=False),
        sa.Column("max_tokens", sa.Integer(), nullable=True),
        sa.Column("system_prompt_id", sa.String(length=36), nullable=True),
        sa.Column("response_format", sa.String(length=20), nullable=False),
        sa.Column("enable_streaming", sa.Boolean(), nullable=False),
        sa.Column("enable_citations", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.CheckConstraint("response_format IN ('markdown', 'json')", name="ck_generation_config_format"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["llm_provider_id"], ["model_providers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["system_prompt_id"], ["prompt_templates.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_generation_configs_llm_provider_id"), "generation_configs", ["llm_provider_id"], unique=False
    )
    op.create_index(
        op.f("ix_generation_configs_system_prompt_id"), "generation_configs", ["system_prompt_id"], unique=False
    )
    op.create_table(
        "retrieval_configs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("label", sa.String(length=255), nullable=True),
        sa.Column("top_k", sa.Integer(), nullable=False),
        sa.Column("candidate_pool_size", sa.Integer(), nullable=False),
        sa.Column("similarity_threshold", sa.Float(), nullable=False),
        sa.Column("search_type", sa.String(length=20), nullable=False),
        sa.Column("hybrid_alpha", sa.Float(), nullable=False),
        sa.Column("reranker_provider_id", sa.String(length=36), nullable=True),
        sa.Column("enable_query_rewrite", sa.Boolean(), nullable=False),
        sa.Column("rewrite_prompt_id", sa.String(length=36), nullable=True),
        sa.Column("enable_context_compression", sa.Boolean(), nullable=False),
        sa.Column("compression_prompt_id", sa.String(length=36), nullable=True),
        sa.Column("enable_multi_query", sa.Boolean(), nullable=False),
        sa.Column("multi_query_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.CheckConstraint(
            "search_type IN ('auto', 'dense', 'bm25', 'hybrid')", name="ck_retrieval_config_search_type"
        ),
        sa.ForeignKeyConstraint(["compression_prompt_id"], ["prompt_templates.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reranker_provider_id"], ["model_providers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["rewrite_prompt_id"], ["prompt_templates.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_retrieval_configs_compression_prompt_id"),
        "retrieval_configs",
        ["compression_prompt_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_retrieval_configs_reranker_provider_id"),
        "retrieval_configs",
        ["reranker_provider_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_retrieval_configs_rewrite_prompt_id"), "retrieval_configs", ["rewrite_prompt_id"], unique=False
    )
    op.create_table(
        "pipelines",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("generation_config_id", sa.String(length=36), nullable=False),
        sa.Column("retrieval_config_id", sa.String(length=36), nullable=False),
        sa.Column("index_config_id", sa.String(length=36), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["generation_config_id"], ["generation_configs.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["index_config_id"], ["index_configs.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["retrieval_config_id"], ["retrieval_configs.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_pipelines_generation_config_id"), "pipelines", ["generation_config_id"], unique=False)
    op.create_index(op.f("ix_pipelines_index_config_id"), "pipelines", ["index_config_id"], unique=False)
    op.create_index(op.f("ix_pipelines_retrieval_config_id"), "pipelines", ["retrieval_config_id"], unique=False)
    op.create_table(
        "assistants",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("workspace_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("active_pipeline_id", sa.String(length=36), nullable=False),
        sa.Column("prompt_collection_id", sa.String(length=36), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.ForeignKeyConstraint(["active_pipeline_id"], ["pipelines.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["prompt_collection_id"], ["prompt_collections.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["workspace_id"], ["workspaces.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_assistants_active_pipeline_id"), "assistants", ["active_pipeline_id"], unique=False)
    op.create_index(
        op.f("ix_assistants_prompt_collection_id"), "assistants", ["prompt_collection_id"], unique=False
    )
    op.create_index(op.f("ix_assistants_workspace_id"), "assistants", ["workspace_id"], unique=False)
    op.create_table(
        "assistant_knowledge_bases",
        sa.Column("assistant_id", sa.String(length=36), nullable=False),
        sa.Column("knowledge_base_id", sa.String(length=36), nullable=False),
        sa.ForeignKeyConstraint(["assistant_id"], ["assistants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["knowledge_base_id"], ["knowledge_bases.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("assistant_id", "knowledge_base_id"),
    )
    op.create_index(
        op.f("ix_assistant_knowledge_bases_knowledge_base_id"),
        "assistant_knowledge_bases",
        ["knowledge_base_id"],
        unique=False,
    )

    index_config_id = _seed_default_pipeline_and_assistants()

    op.drop_table("rag_runtime_settings")

    op.add_column("conversations", sa.Column("assistant_id", sa.String(length=36), nullable=True))
    op.create_index(op.f("ix_conversations_assistant_id"), "conversations", ["assistant_id"], unique=False)
    op.create_foreign_key(
        "conversations_assistant_id_fkey",
        "conversations",
        "assistants",
        ["assistant_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column("documents", sa.Column("knowledge_base_id", sa.String(length=36), nullable=True))
    # nullable=True for now - every existing row is backfilled below, then
    # locked to NOT NULL, same two-step pattern used in
    # 3bf93c6031c2_add_workspaces_and_scope_documents_.py for workspace_id.
    op.add_column("documents", sa.Column("index_config_id", sa.String(length=36), nullable=True))
    op.add_column("documents", sa.Column("pipeline_id", sa.String(length=36), nullable=True))
    op.create_index(op.f("ix_documents_index_config_id"), "documents", ["index_config_id"], unique=False)
    op.create_index(op.f("ix_documents_knowledge_base_id"), "documents", ["knowledge_base_id"], unique=False)
    op.create_index(op.f("ix_documents_pipeline_id"), "documents", ["pipeline_id"], unique=False)
    op.create_foreign_key(
        "documents_pipeline_id_fkey", "documents", "pipelines", ["pipeline_id"], ["id"], ondelete="SET NULL"
    )
    op.create_foreign_key(
        "documents_knowledge_base_id_fkey",
        "documents",
        "knowledge_bases",
        ["knowledge_base_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "documents_index_config_id_fkey",
        "documents",
        "index_configs",
        ["index_config_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    documents_t = table("documents", column("index_config_id", sa.String))
    op.get_bind().execute(
        documents_t.update().where(documents_t.c.index_config_id.is_(None)).values(index_config_id=index_config_id)
    )
    op.alter_column("documents", "index_config_id", nullable=False)


def _seed_default_pipeline_and_assistants() -> str:
    """Seeds the 7 ModelProvider rows matching today's env-sourced defaults
    (core/config.py) plus 3 additional local Ollama LLMs available for
    selection out of the box - one GenerationConfig/RetrievalConfig/IndexConfig from
    those same defaults, one active Pipeline composing them, and one default
    Assistant per existing Workspace bound to that Pipeline - so a fresh
    migration produces immediately-usable data instead of empty catalog
    tables, mirroring how _backfill_personal_workspaces() (see
    3bf93c6031c2_add_workspaces_and_scope_documents_.py) seeded workspaces
    for pre-existing users. Prompt fields are left NULL (fall back to the
    hardcoded defaults in services/rag.py) - nothing requires a prompt row
    to exist yet. Returns the seeded IndexConfig's id, needed by the caller
    to backfill documents.index_config_id."""
    bind = op.get_bind()
    now = datetime.now(UTC)

    providers_t = table(
        "model_providers",
        column("id", sa.String),
        column("kind", sa.String),
        column("provider", sa.String),
        column("model_name", sa.String),
        column("is_active", sa.Boolean),
        column("created_at", sa.DateTime(timezone=True)),
    )
    generation_configs_t = table(
        "generation_configs",
        column("id", sa.String),
        column("llm_provider_id", sa.String),
        column("temperature", sa.Float),
        column("top_p", sa.Float),
        column("response_format", sa.String),
        column("enable_streaming", sa.Boolean),
        column("enable_citations", sa.Boolean),
        column("created_at", sa.DateTime(timezone=True)),
    )
    retrieval_configs_t = table(
        "retrieval_configs",
        column("id", sa.String),
        column("top_k", sa.Integer),
        column("candidate_pool_size", sa.Integer),
        column("similarity_threshold", sa.Float),
        column("search_type", sa.String),
        column("hybrid_alpha", sa.Float),
        column("reranker_provider_id", sa.String),
        column("enable_query_rewrite", sa.Boolean),
        column("enable_context_compression", sa.Boolean),
        column("enable_multi_query", sa.Boolean),
        column("multi_query_count", sa.Integer),
        column("created_at", sa.DateTime(timezone=True)),
    )
    index_configs_t = table(
        "index_configs",
        column("id", sa.String),
        column("chunking_strategy", sa.String),
        column("chunk_size", sa.Integer),
        column("chunk_overlap", sa.Integer),
        column("semantic_similarity_threshold", sa.Float),
        column("embedding_provider_id", sa.String),
        column("created_at", sa.DateTime(timezone=True)),
    )
    pipelines_t = table(
        "pipelines",
        column("id", sa.String),
        column("name", sa.String),
        column("version", sa.Integer),
        column("generation_config_id", sa.String),
        column("retrieval_config_id", sa.String),
        column("index_config_id", sa.String),
        column("is_active", sa.Boolean),
        column("created_at", sa.DateTime(timezone=True)),
    )
    workspaces_t = table("workspaces", column("id", sa.String))
    assistants_t = table(
        "assistants",
        column("id", sa.String),
        column("workspace_id", sa.String),
        column("name", sa.String),
        column("active_pipeline_id", sa.String),
        column("is_default", sa.Boolean),
        column("created_at", sa.DateTime(timezone=True)),
    )

    ollama_llm_id = str(uuid.uuid4())
    qwen3_4b_llm_id = str(uuid.uuid4())
    gemma3_llm_id = str(uuid.uuid4())
    qwen35_llm_id = str(uuid.uuid4())
    ollama_embedding_id = str(uuid.uuid4())
    st_embedding_id = str(uuid.uuid4())
    cross_encoder_id = str(uuid.uuid4())
    bind.execute(
        providers_t.insert(),
        [
            {
                "id": ollama_llm_id,
                "kind": "llm",
                "provider": "ollama",
                "model_name": "llama3.2",
                "is_active": True,
                "created_at": now,
            },
            {
                "id": qwen3_4b_llm_id,
                "kind": "llm",
                "provider": "ollama",
                "model_name": "qwen3:4b",
                "is_active": True,
                "created_at": now,
            },
            {
                "id": gemma3_llm_id,
                "kind": "llm",
                "provider": "ollama",
                "model_name": "gemma3",
                "is_active": True,
                "created_at": now,
            },
            {
                "id": qwen35_llm_id,
                "kind": "llm",
                "provider": "ollama",
                "model_name": "qwen3.5",
                "is_active": True,
                "created_at": now,
            },
            {
                "id": ollama_embedding_id,
                "kind": "embedding",
                "provider": "ollama",
                "model_name": "mxbai-embed-large",
                "is_active": True,
                "created_at": now,
            },
            {
                "id": st_embedding_id,
                "kind": "embedding",
                "provider": "sentence_transformers",
                "model_name": "BAAI/bge-base-en-v1.5",
                "is_active": True,
                "created_at": now,
            },
            {
                "id": cross_encoder_id,
                "kind": "reranker",
                "provider": "cross_encoder",
                "model_name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
                "is_active": True,
                "created_at": now,
            },
        ],
    )
    # seeded for future use, not referenced by the default pipeline itself
    del qwen3_4b_llm_id, gemma3_llm_id, qwen35_llm_id, st_embedding_id

    generation_config_id = str(uuid.uuid4())
    bind.execute(
        generation_configs_t.insert().values(
            id=generation_config_id,
            llm_provider_id=ollama_llm_id,
            temperature=0.7,
            top_p=1.0,
            response_format="markdown",
            enable_streaming=True,
            enable_citations=True,
            created_at=now,
        )
    )

    retrieval_config_id = str(uuid.uuid4())
    bind.execute(
        retrieval_configs_t.insert().values(
            id=retrieval_config_id,
            top_k=5,
            candidate_pool_size=40,
            similarity_threshold=0.0,
            search_type="auto",
            hybrid_alpha=0.5,
            reranker_provider_id=cross_encoder_id,
            enable_query_rewrite=True,
            enable_context_compression=True,
            enable_multi_query=False,
            multi_query_count=3,
            created_at=now,
        )
    )

    index_config_id = str(uuid.uuid4())
    bind.execute(
        index_configs_t.insert().values(
            id=index_config_id,
            chunking_strategy="char",
            chunk_size=1000,
            chunk_overlap=200,
            semantic_similarity_threshold=0.6,
            embedding_provider_id=ollama_embedding_id,
            created_at=now,
        )
    )

    pipeline_id = str(uuid.uuid4())
    bind.execute(
        pipelines_t.insert().values(
            id=pipeline_id,
            name="Default Pipeline",
            version=1,
            generation_config_id=generation_config_id,
            retrieval_config_id=retrieval_config_id,
            index_config_id=index_config_id,
            is_active=True,
            created_at=now,
        )
    )

    workspace_ids = [row[0] for row in bind.execute(sa.select(workspaces_t.c.id))]
    if workspace_ids:
        bind.execute(
            assistants_t.insert(),
            [
                {
                    "id": str(uuid.uuid4()),
                    "workspace_id": workspace_id,
                    "name": "Default Assistant",
                    "active_pipeline_id": pipeline_id,
                    "is_default": True,
                    "created_at": now,
                }
                for workspace_id in workspace_ids
            ],
        )

    return index_config_id


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("documents_index_config_id_fkey", "documents", type_="foreignkey")
    op.drop_constraint("documents_knowledge_base_id_fkey", "documents", type_="foreignkey")
    op.drop_constraint("documents_pipeline_id_fkey", "documents", type_="foreignkey")
    op.drop_index(op.f("ix_documents_pipeline_id"), table_name="documents")
    op.drop_index(op.f("ix_documents_knowledge_base_id"), table_name="documents")
    op.drop_index(op.f("ix_documents_index_config_id"), table_name="documents")
    op.drop_column("documents", "pipeline_id")
    op.drop_column("documents", "index_config_id")
    op.drop_column("documents", "knowledge_base_id")
    op.drop_constraint("conversations_assistant_id_fkey", "conversations", type_="foreignkey")
    op.drop_index(op.f("ix_conversations_assistant_id"), table_name="conversations")
    op.drop_column("conversations", "assistant_id")
    op.create_table(
        "rag_runtime_settings",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("llm_provider", sa.String(length=50), nullable=False),
        sa.Column("llm_model", sa.String(length=255), nullable=False),
        sa.Column("chunking_strategy", sa.String(length=50), nullable=False),
        sa.Column("embedding_provider", sa.String(length=50), nullable=False),
        sa.Column("ollama_embedding_model", sa.String(length=255), nullable=False),
        sa.Column("st_embedding_model", sa.String(length=255), nullable=False),
        sa.Column("reranker_provider", sa.String(length=50), nullable=False),
        sa.Column("rag_reranker_model", sa.String(length=255), nullable=False),
        sa.Column("updated_by", sa.String(length=36), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["updated_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.drop_index(op.f("ix_assistant_knowledge_bases_knowledge_base_id"), table_name="assistant_knowledge_bases")
    op.drop_table("assistant_knowledge_bases")
    op.drop_index(op.f("ix_assistants_workspace_id"), table_name="assistants")
    op.drop_index(op.f("ix_assistants_prompt_collection_id"), table_name="assistants")
    op.drop_index(op.f("ix_assistants_active_pipeline_id"), table_name="assistants")
    op.drop_table("assistants")
    op.drop_index(op.f("ix_pipelines_retrieval_config_id"), table_name="pipelines")
    op.drop_index(op.f("ix_pipelines_index_config_id"), table_name="pipelines")
    op.drop_index(op.f("ix_pipelines_generation_config_id"), table_name="pipelines")
    op.drop_table("pipelines")
    op.drop_index(op.f("ix_retrieval_configs_rewrite_prompt_id"), table_name="retrieval_configs")
    op.drop_index(op.f("ix_retrieval_configs_reranker_provider_id"), table_name="retrieval_configs")
    op.drop_index(op.f("ix_retrieval_configs_compression_prompt_id"), table_name="retrieval_configs")
    op.drop_table("retrieval_configs")
    op.drop_index(op.f("ix_generation_configs_system_prompt_id"), table_name="generation_configs")
    op.drop_index(op.f("ix_generation_configs_llm_provider_id"), table_name="generation_configs")
    op.drop_table("generation_configs")
    op.drop_index(op.f("ix_prompt_templates_collection_id"), table_name="prompt_templates")
    op.drop_table("prompt_templates")
    op.drop_index(op.f("ix_prompt_collections_workspace_id"), table_name="prompt_collections")
    op.drop_table("prompt_collections")
    op.drop_index(op.f("ix_knowledge_bases_workspace_id"), table_name="knowledge_bases")
    op.drop_table("knowledge_bases")
    op.drop_index(op.f("ix_index_configs_embedding_provider_id"), table_name="index_configs")
    op.drop_table("index_configs")
    op.drop_index(op.f("ix_model_providers_kind"), table_name="model_providers")
    op.drop_table("model_providers")
