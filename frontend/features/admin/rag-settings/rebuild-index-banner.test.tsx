import { render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"

import { RebuildIndexBanner } from "./rebuild-index-banner"

const status = vi.fn()

vi.mock("@/features/admin/api", () => ({
  useRebuildIndexStatus: () => ({ data: status() }),
  useStartRebuildIndex: () => ({ mutateAsync: vi.fn() }),
}))

const base = { total: 2, processed: 1, failed: 1, message: null, started_at: null, finished_at: null }

describe("RebuildIndexBanner", () => {
  beforeEach(() => status.mockReset())

  it("says why a rebuild failed and lets it be started again", () => {
    status.mockReturnValue({ ...base, status: "failed", message: "the previous index was kept" })

    render(<RebuildIndexBanner />)

    expect(screen.getByRole("alert")).toHaveTextContent("Last rebuild failed: the previous index was kept")
    expect(screen.getByRole("button", { name: /rebuild index/i })).toBeEnabled()
  })

  it("blocks a second rebuild while one is running", () => {
    status.mockReturnValue({ ...base, status: "running" })

    render(<RebuildIndexBanner />)

    expect(screen.getByText(/1\/2 processed, 1 failed/)).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /rebuild index/i })).toBeDisabled()
  })
})
