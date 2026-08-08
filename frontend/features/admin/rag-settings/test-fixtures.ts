import type { ModelProvider, RagSettings } from "@/features/admin/api"

/** Shared base fixture for RagSettingsResponse - used by general-tab,
 * retrieval-tab, and indexing-tab tests so the full ~35-field shape only
 * needs to be defined once. Individual tests override just the fields they
 * care about via spread. */
export const BASE_SETTINGS: RagSettings = {
  pipeline_id: "pipeline-1",
  pipeline_name: "Default Pipeline",
  pipeline_version: 1,
  llm_provider_id: "prov-llm",
  llm_provider: "ollama",
  llm_model: "llama3.2",
  llm_temperature: 0.7,
  llm_top_p: 1,
  llm_max_tokens: null,
  system_prompt_id: null,
  system_prompt: null,
  response_format: "markdown",
  enable_streaming: true,
  enable_citations: true,
  rag_top_k: 5,
  rag_candidate_pool_size: 40,
  rag_similarity_threshold: 0,
  search_type: "auto",
  hybrid_alpha: 0.5,
  reranker_provider_id: null,
  reranker_provider: null,
  reranker_model: null,
  enable_query_rewrite: true,
  rewrite_prompt_id: null,
  rewrite_prompt: null,
  enable_context_compression: true,
  compression_prompt_id: null,
  compression_prompt: null,
  enable_multi_query: false,
  multi_query_count: 3,
  chunking_strategy: "char",
  chunk_size: 1000,
  chunk_overlap: 200,
  semantic_similarity_threshold: 0.6,
  embedding_provider_id: "prov-embed",
  embedding_provider: "ollama",
  embedding_model: "mxbai-embed-large",
  updated_at: "2026-01-01T00:00:00Z",
  updated_by: null,
  warning: null,
}

export function makeProvider(overrides: Partial<ModelProvider>): ModelProvider {
  return {
    id: "prov-1",
    kind: "llm",
    provider: "ollama",
    model_name: "llama3.2",
    display_name: null,
    base_url: null,
    secret_env_var: null,
    config: null,
    is_active: true,
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  }
}
