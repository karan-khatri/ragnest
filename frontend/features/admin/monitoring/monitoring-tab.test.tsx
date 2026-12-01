import { render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

const { useMonitoring } = vi.hoisted(() => ({ useMonitoring: vi.fn() }))
vi.mock("./api", () => ({ useMonitoring }))

// eslint-disable-next-line import/first
import type { MonitoringSummary } from "./api"
// eslint-disable-next-line import/first
import { axisTicks, formatCount, formatDuration } from "./format"
// eslint-disable-next-line import/first
import { MonitoringTab } from "./monitoring-tab"

const slot = { start: "2026-11-30T14:00:00Z", answered: 3, failed: 1, llm_tokens: 900, embedding_tokens: 40, rerank_tokens: 0 }

const SUMMARY: MonitoringSummary = {
  range: "24h",
  since: "2026-11-29T15:00:00Z",
  bucket: "hour",
  questions: { total: 4, failed: 1, median_ms: 4200, p95_ms: 97_000, median_first_token_ms: 850 },
  steps: [{ step: "search", count: 4, median_ms: 3000, p95_ms: 80_000 }],
  timeline: [slot],
  models: [
    { call_type: "llm", provider: "gateway", model: "big-model", calls: 12, errors: 1, median_ms: 2000, input_tokens: 12_000, output_tokens: 900 },
  ],
  recent_questions: [
    {
      id: "q1", created_at: "2026-11-30T14:05:00Z", intent: "list", llm_model: "big-model", total_ms: 97_000,
      first_token_ms: 90_000, steps: { rewrite: 5000, search: 80_000 }, retrieved: 8, cited: 3, success: true,
      error_message: null,
    },
  ],
  documents_by_status: { completed: 2, awaiting_parse: 1 },
  recent_indexing: [
    { created_at: "2026-11-30T13:00:00Z", document: "book.pdf", parser: "docling", chunk_count: 1545, duration_ms: 1_680_000, success: true, error_message: null },
  ],
  errors: [{ created_at: "2026-11-30T14:00:00Z", source: "model call", subject: "gateway / big-model", message: "rate limited" }],
  error_count: 1,
}

const result = (data: MonitoringSummary | undefined, extra: object = {}) => ({
  data,
  error: null,
  isLoading: false,
  isFetching: false,
  isPlaceholderData: false,
  refetch: vi.fn(),
  ...extra,
})

/** The stat tile with this label. */
const tile = (label: string) => screen.getByText(label, { selector: "dt" }).parentElement as HTMLElement

describe("MonitoringTab", () => {
  beforeEach(() => useMonitoring.mockReset().mockReturnValue(result(SUMMARY)))

  it("summarises questions, times, tokens and errors", () => {
    render(<MonitoringTab />)

    expect(tile("Questions")).toHaveTextContent("41 failed")
    expect(tile("Typical answer time")).toHaveTextContent("4.2 s95% within 1 min 37 s")
    expect(tile("First words after")).toHaveTextContent("850 ms")
    expect(tile("Tokens")).toHaveTextContent("12.9K12K in · 900 out")
    expect(screen.getByText("rate limited")).toBeInTheDocument()
    expect(screen.getByText("Searching (1 min 20 s)")).toBeInTheDocument()
    expect(screen.getByText("3 of 8")).toBeInTheDocument()
    expect(screen.getByText("book.pdf")).toBeInTheDocument()
    expect(screen.getByText("2 completed · 1 awaiting parse")).toBeInTheDocument()
  })

  it("shows a column's numbers on focus and offers the same as a table", async () => {
    const user = userEvent.setup()
    render(<MonitoringTab />)

    const column = screen.getByRole("button", { name: /Answered 3, Failed 1$/ })
    await user.click(column)

    expect(screen.getByRole("status")).toHaveTextContent("3Answered1Failed")
    const table = screen.getByRole("table", { name: "Tokens", hidden: true })
    expect(within(table).getByText("900")).toBeInTheDocument()
  })

  it("says a chart is empty instead of drawing a blank grid", () => {
    useMonitoring.mockReturnValue(result({ ...SUMMARY, timeline: [{ ...slot, answered: 0, failed: 0 }] }))

    render(<MonitoringTab />)

    expect(screen.getAllByText("No questions recorded in this period.").length).toBeGreaterThan(0)
    expect(screen.queryByRole("button", { name: /Answered 0/ })).not.toBeInTheDocument()
    expect(screen.getByRole("button", { name: /Language model 900/ })).toBeInTheDocument()
  })

  it("loads the range that is picked", async () => {
    const user = userEvent.setup()
    render(<MonitoringTab />)
    expect(useMonitoring).toHaveBeenLastCalledWith("24h")

    await user.click(screen.getByRole("button", { name: "Last 7 days" }))

    expect(useMonitoring).toHaveBeenLastCalledWith("7d")
    expect(screen.getByRole("button", { name: "Last 7 days" })).toHaveAttribute("aria-pressed", "true")
  })

  it("says so when there is nothing yet", () => {
    useMonitoring.mockReturnValue(
      result({
        ...SUMMARY,
        questions: { total: 0, failed: 0, median_ms: null, p95_ms: null, median_first_token_ms: null },
        steps: [], models: [], recent_questions: [], recent_indexing: [], errors: [], error_count: 0,
        documents_by_status: {},
      }),
    )

    render(<MonitoringTab />)

    expect(tile("Typical answer time")).toHaveTextContent("–")
    expect(screen.getByText("Nothing failed.")).toBeInTheDocument()
    expect(screen.getByText("No model calls in this period.")).toBeInTheDocument()
  })

  it("shows why the data could not be loaded", () => {
    useMonitoring.mockReturnValue(result(undefined, { error: new Error("Missing permission") }))

    render(<MonitoringTab />)

    expect(screen.getByText("Missing permission")).toBeInTheDocument()
  })
})

describe("formatting", () => {
  it("writes durations in the unit that reads best", () => {
    expect([0, 999, 1000, 9950, 59_999, 60_000, null].map(formatDuration)).toEqual([
      "0 ms", "999 ms", "1.0 s", "10 s", "1 min 0 s", "1 min 0 s", "–",
    ])
  })

  it("shortens large counts", () => {
    expect([950, 9999, 12_900, 586_065].map(formatCount)).toEqual(["950", "9,999", "12.9K", "586.1K"])
  })

  it("picks round axis ticks that reach the largest value", () => {
    expect(axisTicks(0)).toEqual([0, 1])
    expect(axisTicks(3)).toEqual([0, 1, 2, 3])
    expect(axisTicks(37)).toEqual([0, 10, 20, 30, 40])
    expect(axisTicks(586_065)).toEqual([0, 200_000, 400_000, 600_000])
  })
})
