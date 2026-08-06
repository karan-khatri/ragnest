import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

const useWorkspacesMock = vi.fn()
vi.mock("./api", () => ({
  useWorkspaces: () => useWorkspacesMock(),
  useCreateWorkspace: () => ({ mutate: vi.fn(), isPending: false }),
}))

// eslint-disable-next-line import/first
import { useWorkspaceStore } from "./store"
// eslint-disable-next-line import/first
import { WorkspaceSwitcher } from "./workspace-switcher"

const WORKSPACES = [
  { id: "ws-1", name: "Personal" },
  { id: "ws-2", name: "Team Workspace" },
]

describe("WorkspaceSwitcher", () => {
  beforeEach(() => {
    localStorage.clear()
    useWorkspaceStore.setState({ activeWorkspaceId: null })
    useWorkspacesMock.mockReturnValue({ data: WORKSPACES, isLoading: false })
  })

  it("defaults to the first workspace once loaded, if none is active", () => {
    render(<WorkspaceSwitcher />)

    expect(useWorkspaceStore.getState().activeWorkspaceId).toBe("ws-1")
    expect(screen.getByRole("button", { name: /personal/i })).toBeInTheDocument()
  })

  it("falls back to the first workspace if the stored active id no longer belongs to this account", () => {
    useWorkspaceStore.setState({ activeWorkspaceId: "stale-id-from-another-account" })

    render(<WorkspaceSwitcher />)

    expect(useWorkspaceStore.getState().activeWorkspaceId).toBe("ws-1")
  })

  it("switches the active workspace when a different one is selected from the dropdown", async () => {
    useWorkspaceStore.setState({ activeWorkspaceId: "ws-1" })
    const user = userEvent.setup()
    render(<WorkspaceSwitcher />)

    await user.click(screen.getByRole("button", { name: /personal/i }))
    await user.click(screen.getByRole("menuitem", { name: /team workspace/i }))

    expect(useWorkspaceStore.getState().activeWorkspaceId).toBe("ws-2")
  })

  it("shows a loading skeleton instead of the switcher while workspaces are loading", () => {
    useWorkspacesMock.mockReturnValue({ data: undefined, isLoading: true })

    render(<WorkspaceSwitcher />)

    expect(screen.queryByRole("button")).not.toBeInTheDocument()
  })
})
