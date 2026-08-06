import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

const useModelProvidersMock = vi.fn()
const createProviderMutateAsync = vi.fn()
const updateProviderMutateAsync = vi.fn()
const deleteProviderMutateAsync = vi.fn()
vi.mock("@/features/admin/api", () => ({
  useModelProviders: (kind: string | undefined, options: unknown) => useModelProvidersMock(kind, options),
  useCreateModelProvider: () => ({ mutateAsync: createProviderMutateAsync, isPending: false }),
  useUpdateModelProvider: () => ({ mutateAsync: updateProviderMutateAsync, isPending: false }),
  useDeleteModelProvider: () => ({ mutateAsync: deleteProviderMutateAsync, isPending: false }),
}))

// eslint-disable-next-line import/first
import { ProvidersTab } from "./providers-tab"

const PROVIDERS = [
  {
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
  },
]

describe("ProvidersTab", () => {
  beforeEach(() => {
    useModelProvidersMock.mockReset().mockReturnValue({ data: PROVIDERS, isLoading: false })
    createProviderMutateAsync.mockReset()
    updateProviderMutateAsync.mockReset()
    deleteProviderMutateAsync.mockReset()
  })

  it("lists every provider row with its kind, provider, and model", () => {
    render(<ProvidersTab />)

    expect(screen.getByText("ollama")).toBeInTheDocument()
    expect(screen.getByText("llama3.2")).toBeInTheDocument()
  })

  it("opens the add-provider modal in create mode", async () => {
    const user = userEvent.setup()
    render(<ProvidersTab />)

    await user.click(screen.getByRole("button", { name: /add provider/i }))

    const dialog = await screen.findByRole("dialog")
    // Both the dialog's title and its submit button read "Add provider" -
    // check the submit button specifically, since that's what confirms
    // create mode (vs. edit mode's "Save changes").
    expect(within(dialog).getByRole("button", { name: /^add provider$/i })).toBeInTheDocument()
  })

  it("opens the edit modal pre-filled with the row's data", async () => {
    const user = userEvent.setup()
    render(<ProvidersTab />)

    await user.click(screen.getByRole("button", { name: /^edit$/i }))

    const dialog = await screen.findByRole("dialog")
    expect(within(dialog).getByDisplayValue("llama3.2")).toBeInTheDocument()
  })

  it("toggles a provider's active status via the row switch", async () => {
    const user = userEvent.setup()
    render(<ProvidersTab />)

    await user.click(screen.getByRole("switch"))

    await waitFor(() =>
      expect(updateProviderMutateAsync).toHaveBeenCalledWith({
        providerId: "prov-1",
        changes: { is_active: false },
      }),
    )
  })

  it("deletes a provider after confirming", async () => {
    const user = userEvent.setup()
    render(<ProvidersTab />)

    await user.click(screen.getByRole("button", { name: /^delete$/i }))
    const dialog = await screen.findByRole("dialog")
    await user.click(within(dialog).getByRole("button", { name: /^delete$/i }))

    await waitFor(() => expect(deleteProviderMutateAsync).toHaveBeenCalledWith("prov-1"))
  })
})
