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

function thread(citations: NonNullable<Message["citations"]>, onOpenSource = vi.fn()) {
  const message: Message = {
    id: "m-1",
    role: "assistant",
    content: "An answer",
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
