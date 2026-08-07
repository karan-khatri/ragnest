import { render, screen, within } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

vi.mock("@/features/admin/api", () => ({
  usePromptTemplates: () => ({ data: [] }),
  useCreatePromptTemplate: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))

// eslint-disable-next-line import/first
import type { RagSettings } from "@/features/admin/api"
// eslint-disable-next-line import/first
import { GeneralTab } from "./general-tab"

const SETTINGS: RagSettings = {
  pipeline_id: "pipeline-1",
  pipeline_name: "Default Pipeline",
  pipeline_version: 1,
  llm_provider_id: "prov-inactive",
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
  embedding_provider_id: "embed-1",
  embedding_provider: "ollama",
  embedding_model: "mxbai-embed-large",
  updated_at: "2026-01-01T00:00:00Z",
  updated_by: null,
  warning: null,
}

describe("GeneralTab", () => {
  it("still shows the currently-configured LLM provider as selected even after it's been deactivated", () => {
    // Regression test: the provider Select used to be fed only
    // useModelProviders(kind) with its default activeOnly: true - if the
    // pipeline's *currently configured* provider was deactivated from the
    // Providers tab, it would silently disappear from this list, the
    // Select's value would match no option, and it would render blank -
    // looking like nothing was configured when something actually was.
    render(
      <GeneralTab
        settings={SETTINGS}
        draft={{}}
        setField={vi.fn()}
        llmProviders={[
          {
            id: "prov-inactive",
            kind: "llm",
            provider: "ollama",
            model_name: "llama3.2",
            display_name: null,
            base_url: null,
            secret_env_var: null,
            config: null,
            is_active: false,
            created_at: "2026-01-01T00:00:00Z",
          },
        ]}
      />,
    )

    expect(screen.getByText("ollama - llama3.2 (inactive)")).toBeInTheDocument()
  })

  it("does not label an active provider as inactive", () => {
    render(
      <GeneralTab
        settings={SETTINGS}
        draft={{}}
        setField={vi.fn()}
        llmProviders={[
          {
            id: "prov-inactive",
            kind: "llm",
            provider: "ollama",
            model_name: "llama3.2",
            display_name: null,
            base_url: null,
            secret_env_var: null,
            config: null,
            is_active: true,
            created_at: "2026-01-01T00:00:00Z",
          },
        ]}
      />,
    )

    const trigger = screen.getByRole("combobox", { name: /provider & model/i })
    expect(within(trigger).getByText("ollama - llama3.2")).toBeInTheDocument()
  })
})
