import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

const useModelProvidersMock = vi.fn()
const updateSettingsMutateAsync = vi.fn()
vi.mock("@/features/admin/api", () => ({
  useModelProviders: (kind: string | undefined, options: unknown) => useModelProvidersMock(kind, options),
  useUpdateRagSettings: () => ({ mutateAsync: updateSettingsMutateAsync, isPending: false }),
  useCreateModelProvider: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useUpdateModelProvider: () => ({ mutateAsync: vi.fn(), isPending: false }),
  useDeleteModelProvider: () => ({ mutateAsync: vi.fn(), isPending: false }),
}))

// eslint-disable-next-line import/first
import { PipelineSetup } from "./pipeline-setup"

function provider(id: string, kind: string, model: string) {
  return {
    id,
    kind,
    provider: "my-gateway",
    model_name: model,
    display_name: model,
    base_url: "https://api.example.com/v1",
    secret_env_var: null,
    config: null,
    is_active: true,
    created_at: "2026-01-01T00:00:00Z",
  }
}

describe("PipelineSetup", () => {
  beforeEach(() => {
    updateSettingsMutateAsync.mockReset()
    useModelProvidersMock.mockReset().mockImplementation((kind: string | undefined) => ({
      data:
        kind === "llm"
          ? [provider("llm-1", "llm", "chat-model")]
          : kind === "embedding"
            ? [provider("emb-1", "embedding", "embed-model")]
            : [],
      isLoading: false,
    }))
  })

  it("creates the pipeline from the chosen LLM and embedding model", async () => {
    const user = userEvent.setup()
    render(<PipelineSetup />)
    const create = screen.getByRole("button", { name: /create pipeline/i })
    expect(create).toBeDisabled()

    await user.click(screen.getByRole("combobox", { name: /^llm$/i }))
    await user.click(await screen.findByRole("option", { name: "chat-model" }))
    await user.click(screen.getByRole("combobox", { name: /embedding model/i }))
    await user.click(await screen.findByRole("option", { name: "embed-model" }))
    await user.click(create)

    await waitFor(() =>
      expect(updateSettingsMutateAsync).toHaveBeenCalledWith({
        llm_provider_id: "llm-1",
        embedding_provider_id: "emb-1",
      }),
    )
  })

  it("offers a free-text provider name when adding a provider", async () => {
    const user = userEvent.setup()
    render(<PipelineSetup />)

    await user.click(screen.getByRole("button", { name: /add provider/i }))

    expect(await screen.findByRole("textbox", { name: /^provider$/i })).toHaveValue("")
  })
})
