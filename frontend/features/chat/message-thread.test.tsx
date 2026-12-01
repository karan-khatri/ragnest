import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, expect, it, vi } from "vitest"

import type { Message } from "./api"
import { MessageThread } from "./message-thread"

const citation = {
  document: "book.pdf",
  page: 238,
  page_label: "219",
  section: "Plugins",
  score: 0.9,
  document_id: "doc-1",
  passage: "first passage",
}

function thread(
  citations: NonNullable<Message["citations"]>,
  onOpenSource = vi.fn(),
  content = "An answer",
) {
  const message: Message = {
    id: "m-1",
    role: "assistant",
    content,
    citations,
    created_at: "2026-01-01T00:00:00Z",
  }
  render(
    <MessageThread
      messages={[message]}
      streamingText={null}
      isStreaming={false}
      isLoading={false}
      error={null}
      onOpenSource={onOpenSource}
    />,
  )
  return onOpenSource
}

describe("MessageThread sources", () => {
  it("opens a source with every passage retrieved from that place", async () => {
    const user = userEvent.setup()
    const onOpenSource = thread([citation, { ...citation, passage: "second passage" }])

    // Two chunks of one section are one source.
    await user.click(screen.getByRole("button", { name: /book\.pdf/ }))

    expect(onOpenSource).toHaveBeenCalledWith({
      documentId: "doc-1",
      fileName: "book.pdf",
      page: 238,
      pageLabel: "219",
      section: "Plugins",
      passages: ["first passage", "second passage"],
    })
  })

  it("keeps sources from different documents with the same name apart", () => {
    thread([citation, { ...citation, document_id: "doc-2" }])

    expect(screen.getAllByRole("button", { name: /book\.pdf/ })).toHaveLength(2)
  })

  it("leaves sources saved without a document unclickable", () => {
    thread([{ document: "old.pdf", page: 3, section: null, score: 0.5 }])

    expect(screen.getByText("old.pdf")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /old\.pdf/ })).not.toBeInTheDocument()
  })

  it("still links web sources out", () => {
    thread([{ document: "A web page", page: null, section: null, score: 0, url: "https://example.com/a" }])

    expect(screen.getByRole("link", { name: /a web page/i })).toHaveAttribute("href", "https://example.com/a")
  })
})

const used = { ...citation, ref: 1, cited: true }
const unused = {
  ...citation,
  page: 132,
  page_label: "113",
  section: "Coverage",
  passage: "coverage text",
  ref: 2,
  cited: false,
}

describe("MessageThread cited sources", () => {
  it("lists what the answer used and folds the rest away", async () => {
    const user = userEvent.setup()
    thread([used, unused], vi.fn(), "Listed here [1].")

    expect(screen.getByText("Source")).toBeInTheDocument()
    expect(screen.getByText("219", { exact: false, selector: "span.bg-mark.rounded-md" })).toBeInTheDocument()
    expect(screen.queryByText("p. 113")).not.toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: /also searched \(1\)/i }))

    expect(screen.getByText("p. 113")).toBeInTheDocument()
  })

  it("opens the passage a number in the answer points to", async () => {
    const user = userEvent.setup()
    const onOpenSource = thread(
      [used, { ...used, passage: "same passage, second chunk" }, unused],
      vi.fn(),
      "Listed here [1].",
    )

    await user.click(screen.getByRole("button", { name: "Source 1, book.pdf, page 219" }))

    expect(onOpenSource).toHaveBeenCalledWith(
      expect.objectContaining({ page: 238, passages: ["first passage", "same passage, second chunk"] }),
    )
  })

  it("turns grouped numbers into one marker each, and leaves code and unknown numbers alone", () => {
    thread(
      [used, { ...unused, cited: true }],
      vi.fn(),
      "Both [1, 2]. Use `list[1]` or args[2]. Unknown [7].",
    )

    expect(screen.getByRole("button", { name: /^Source 1,/ })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: /^Source 2,/ })).toBeInTheDocument()
    expect(screen.getByText("list[1]")).toBeInTheDocument()
    expect(screen.getByText(/args\[2\]/)).toHaveTextContent("Unknown [7].")
  })

  it("links a web source's number out", () => {
    thread(
      [{ document: "A page", page: null, section: null, score: 0, url: "https://example.com/a", ref: 1, cited: true }],
      vi.fn(),
      "From the web [1].",
    )

    expect(screen.getByRole("link", { name: "Source 1, A page" })).toHaveAttribute("href", "https://example.com/a")
  })

  it("lists every source, and leaves the text alone, when the answer cited nothing", () => {
    thread([{ ...citation, ref: 1 }, { ...unused, cited: null }], vi.fn(), "No markers [1].")

    expect(screen.getByText("2 sources")).toBeInTheDocument()
    expect(screen.getByText("No markers [1].")).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /also searched/i })).not.toBeInTheDocument()
  })
})
