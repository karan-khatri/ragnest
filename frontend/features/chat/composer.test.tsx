import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

const useConversationMock = vi.fn()
const updateModelMutate = vi.fn()
vi.mock("@/features/chat/api", () => ({
  useConversation: (id: string) => useConversationMock(id),
  useLlmModels: () => ({
    data: [
      { provider: "ollama", model: "llama3.2", label: "llama3.2 (ollama)" },
      { provider: "ollama", model: "qwen3-vl:8b", label: "Qwen3-VL 8B" },
    ],
  }),
  useUpdateConversationModel: () => ({ mutate: updateModelMutate, isPending: false }),
}))

vi.mock("@/features/documents/api", () => ({
  useConversationDocuments: () => ({ data: [] }),
  useInvalidateConversationDocuments: () => vi.fn(),
  usePresignConversationUploads: () => ({ mutateAsync: vi.fn() }),
}))

// eslint-disable-next-line import/first
import { Composer } from "./composer"

describe("Composer's ModelPicker", () => {
  beforeEach(() => {
    updateModelMutate.mockReset()
    useConversationMock.mockReset().mockReturnValue({
      data: { llm_provider: "ollama", llm_model: "llama3.2" },
    })
  })

  it("shows the conversation's current model as the selected value", () => {
    render(<Composer onSend={vi.fn()} disabled={false} conversationId="conv-1" />)

    const trigger = screen.getByRole("combobox")
    expect(within(trigger).getByText(/llama3.2/i)).toBeInTheDocument()
  })

  it("switches the conversation's model when a different option is picked", async () => {
    const user = userEvent.setup()
    render(<Composer onSend={vi.fn()} disabled={false} conversationId="conv-1" />)

    await user.click(screen.getByRole("combobox"))
    await user.click(screen.getByRole("option", { name: "Qwen3-VL 8B" }))

    expect(updateModelMutate).toHaveBeenCalledWith(
      { conversationId: "conv-1", llmProvider: "ollama", llmModel: "qwen3-vl:8b" },
      expect.anything(),
    )
  })

  it("does not fire a mutation when re-selecting the already-active model", async () => {
    const user = userEvent.setup()
    render(<Composer onSend={vi.fn()} disabled={false} conversationId="conv-1" />)

    await user.click(screen.getByRole("combobox"))
    await user.click(screen.getByRole("option", { name: /llama3.2/i }))

    expect(updateModelMutate).not.toHaveBeenCalled()
  })

  it("does not warn about switching the Select between uncontrolled and controlled", () => {
    // Same regression class as prompt-editor.test.tsx - the picker's value
    // always resolves to a real model (falls back to models[0] if the
    // conversation's stored provider/model doesn't match any option), so it
    // must never render with an undefined/null controlled value.
    const consoleError = vi.spyOn(console, "error").mockImplementation(() => {})

    render(<Composer onSend={vi.fn()} disabled={false} conversationId="conv-1" />)

    const uncontrolledWarnings = consoleError.mock.calls.filter((call) =>
      String(call[0]).includes("uncontrolled"),
    )
    expect(uncontrolledWarnings).toHaveLength(0)
    consoleError.mockRestore()
  })
})
