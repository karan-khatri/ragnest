import { render, screen, within } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

vi.mock("@/features/admin/api", () => ({
  usePromptTemplates: () => ({ data: [] }),
  useCreatePromptTemplate: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))

// eslint-disable-next-line import/first
import { RetrievalTab } from "./retrieval-tab"
// eslint-disable-next-line import/first
import { BASE_SETTINGS, makeProvider } from "./test-fixtures"

describe("RetrievalTab", () => {
  it("still shows the currently-configured reranker as selected even after it's been deactivated", () => {
    // Same regression class as GeneralTab's provider Select - see that
    // test's comment. The reranker picker additionally mixes a "None" (no
    // reranker) sentinel value into the same Select, which must keep
    // working alongside a deactivated real provider.
    render(
      <RetrievalTab
        settings={{ ...BASE_SETTINGS, reranker_provider_id: "prov-inactive", reranker_provider: "cross_encoder" }}
        draft={{}}
        setField={vi.fn()}
        rerankerProviders={[
          makeProvider({
            id: "prov-inactive",
            kind: "reranker",
            provider: "cross_encoder",
            model_name: "ms-marco-MiniLM-L-6-v2",
            is_active: false,
          }),
        ]}
      />,
    )

    expect(screen.getByText("cross_encoder - ms-marco-MiniLM-L-6-v2 (inactive)")).toBeInTheDocument()
  })

  it("shows 'None' as selected when reranking is disabled", () => {
    render(
      <RetrievalTab
        settings={{ ...BASE_SETTINGS, reranker_provider_id: null, reranker_provider: null }}
        draft={{}}
        setField={vi.fn()}
        rerankerProviders={[]}
      />,
    )

    const trigger = screen.getByRole("combobox", { name: /reranker/i })
    expect(within(trigger).getByText(/none/i)).toBeInTheDocument()
  })
})
