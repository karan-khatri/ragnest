import { render, screen, within } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

// IndexingTab unconditionally renders RebuildIndexBanner, which calls these.
vi.mock("@/features/admin/api", () => ({
  useRebuildIndexStatus: () => ({ data: { status: "idle", total: 0, processed: 0, failed: 0 } }),
  useStartRebuildIndex: () => ({ mutateAsync: vi.fn() }),
}))

// eslint-disable-next-line import/first
import { IndexingTab } from "./indexing-tab"
// eslint-disable-next-line import/first
import { BASE_SETTINGS, makeProvider } from "./test-fixtures"

describe("IndexingTab", () => {
  it("still shows the currently-configured embedding provider as selected even after it's been deactivated", () => {
    // Same regression class as GeneralTab/RetrievalTab's provider Selects.
    render(
      <IndexingTab
        settings={{ ...BASE_SETTINGS, embedding_provider_id: "prov-inactive" }}
        draft={{}}
        setField={vi.fn()}
        embeddingProviders={[
          makeProvider({
            id: "prov-inactive",
            kind: "embedding",
            provider: "ollama",
            model_name: "mxbai-embed-large",
            is_active: false,
          }),
        ]}
      />,
    )

    const trigger = screen.getByRole("combobox", { name: /embedding provider/i })
    expect(within(trigger).getByText("ollama - mxbai-embed-large (inactive)")).toBeInTheDocument()
  })

  it("only shows the semantic similarity threshold slider when chunking strategy is semantic", () => {
    const { rerender } = render(
      <IndexingTab
        settings={{ ...BASE_SETTINGS, chunking_strategy: "char" }}
        draft={{}}
        setField={vi.fn()}
        embeddingProviders={[makeProvider({ id: "prov-embed" })]}
      />,
    )
    expect(screen.queryByText(/semantic similarity threshold/i)).not.toBeInTheDocument()

    rerender(
      <IndexingTab
        settings={{ ...BASE_SETTINGS, chunking_strategy: "semantic" }}
        draft={{}}
        setField={vi.fn()}
        embeddingProviders={[makeProvider({ id: "prov-embed" })]}
      />,
    )
    expect(screen.getByText(/semantic similarity threshold/i)).toBeInTheDocument()
  })
})
