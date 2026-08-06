import { render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("next/navigation", () => ({
  usePathname: () => "/chat",
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock("@/features/chat/api", () => ({
  useConversations: () => ({ data: [], isLoading: false }),
  useDeleteConversation: () => ({ mutateAsync: vi.fn() }),
  useRenameConversation: () => ({ mutate: vi.fn(), isPending: false }),
}))

vi.mock("@/features/workspaces/workspace-switcher", () => ({
  WorkspaceSwitcher: () => null,
}))

vi.mock("@/features/auth/api", () => ({
  logout: vi.fn(),
}))

// eslint-disable-next-line import/first
import { useAuthStore } from "@/features/auth/store"
// eslint-disable-next-line import/first
import { Sidebar } from "./sidebar"

function setUser(permissions: string[]) {
  useAuthStore.setState({
    user: {
      id: "1",
      email: "user@example.com",
      roles: [],
      permissions,
      platform_rank: null,
      created_at: "2024-01-01T00:00:00Z",
    },
    accessToken: "token",
    status: "authenticated",
  })
}

describe("Sidebar RBAC-gated navigation", () => {
  beforeEach(() => {
    useAuthStore.setState({ user: null, accessToken: null, status: "idle" })
  })

  it("hides every admin nav item for a user with no platform permissions", () => {
    setUser([])
    render(<Sidebar />)

    expect(screen.queryByRole("link", { name: /admin/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /roles/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /rag settings/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /audit log/i })).not.toBeInTheDocument()

    // The always-visible items are still there.
    expect(screen.getByRole("link", { name: /chat/i })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /documents/i })).toBeInTheDocument()
  })

  it("shows only the nav items matching the user's actual permissions", () => {
    setUser(["platform.rag_settings.manage"])
    render(<Sidebar />)

    expect(screen.getByRole("link", { name: /rag settings/i })).toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /^admin$/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /roles/i })).not.toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /audit log/i })).not.toBeInTheDocument()
  })

  it("shows every admin nav item for a user holding all the relevant permissions", () => {
    setUser([
      "platform.users.manage",
      "platform.roles.manage",
      "platform.rag_settings.manage",
    ])
    render(<Sidebar />)

    expect(screen.getByRole("link", { name: /^admin$/i })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /roles/i })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /rag settings/i })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /audit log/i })).toBeInTheDocument()
  })
})
