import { render, screen, within } from "@testing-library/react"
import { describe, expect, it, vi } from "vitest"

vi.mock("@/features/admin/api", () => ({
  usePromptTemplates: () => ({ data: [] }),
  useCreatePromptTemplate: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))

// eslint-disable-next-line import/first
import { GeneralTab } from "./general-tab"
// eslint-disable-next-line import/first
import { BASE_SETTINGS, makeProvider } from "./test-fixtures"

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
        settings={{ ...BASE_SETTINGS, llm_provider_id: "prov-inactive" }}
        draft={{}}
        setField={vi.fn()}
        llmProviders={[makeProvider({ id: "prov-inactive", is_active: false })]}
      />,
    )

    expect(screen.getByText("ollama - llama3.2 (inactive)")).toBeInTheDocument()
  })

  it("does not label an active provider as inactive", () => {
    render(
      <GeneralTab
        settings={{ ...BASE_SETTINGS, llm_provider_id: "prov-active" }}
        draft={{}}
        setField={vi.fn()}
        llmProviders={[makeProvider({ id: "prov-active", is_active: true })]}
      />,
    )

    const trigger = screen.getByRole("combobox", { name: /provider & model/i })
    expect(within(trigger).getByText("ollama - llama3.2")).toBeInTheDocument()
  })
})
