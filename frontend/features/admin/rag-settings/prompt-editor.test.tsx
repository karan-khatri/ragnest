import { render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

const usePromptTemplatesMock = vi.fn()
const createTemplateMutateAsync = vi.fn()
vi.mock("@/features/admin/api", () => ({
  usePromptTemplates: (role: string) => usePromptTemplatesMock(role),
  useCreatePromptTemplate: () => ({ mutateAsync: createTemplateMutateAsync, isPending: false }),
}))

// eslint-disable-next-line import/first
import { PromptEditor } from "./prompt-editor"

describe("PromptEditor", () => {
  beforeEach(() => {
    usePromptTemplatesMock.mockReset().mockReturnValue({
      data: [{ id: "tpl-1", role: "system", name: "Support", content: "Be helpful.", version: 1, is_active: true, created_at: "2026-01-01T00:00:00Z" }],
    })
    createTemplateMutateAsync.mockReset()
  })

  it("does not warn about switching between an uncontrolled and controlled Select when activeTemplateId starts null", () => {
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {})

    const { rerender } = render(
      <PromptEditor role="system" label="System Prompt" activeTemplateId={null} activeContent={null} onActivate={vi.fn()} />,
    )
    // Simulate the parent re-rendering after the setting resolves/activates -
    // this exact null -> string transition is what previously tripped Base
    // UI's "component is changing the uncontrolled value state of Select to
    // be controlled" warning (value={id ?? undefined} flips between
    // undefined and a string; value={id ?? null} stays controlled throughout).
    rerender(
      <PromptEditor role="system" label="System Prompt" activeTemplateId="tpl-1" activeContent="Be helpful." onActivate={vi.fn()} />,
    )

    const uncontrolledWarnings = consoleError.mock.calls.filter((call) =>
      String(call[0]).includes("uncontrolled"),
    )
    expect(uncontrolledWarnings).toHaveLength(0)

    consoleError.mockRestore()
  })

  it("shows the currently active template's name and version", () => {
    render(
      <PromptEditor role="system" label="System Prompt" activeTemplateId="tpl-1" activeContent="Be helpful." onActivate={vi.fn()} />,
    )

    expect(screen.getByText("Support (v1)")).toBeInTheDocument()
  })
})
