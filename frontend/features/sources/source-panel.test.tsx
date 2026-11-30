import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

const { useDocumentFile } = vi.hoisted(() => ({ useDocumentFile: vi.fn() }))
vi.mock("./api", () => ({ useDocumentFile }))
// The reader itself needs a real browser (canvas, workers): stand in for it.
vi.mock("next/dynamic", () => ({
  default: () =>
    function FakeReader({ url, target }: { url: string; target: { page: number } }) {
      return <div data-testid="reader" data-url={url} data-page={target.page} />
    },
}))

// eslint-disable-next-line import/first
import { SourcePanel } from "./source-panel"

const TARGET = {
  documentId: "doc-1",
  fileName: "book.pdf",
  page: 238,
  pageLabel: "219",
  section: "Chapter 9 > Plugins",
  passages: ["some passage"],
}

describe("SourcePanel", () => {
  beforeEach(() => {
    useDocumentFile.mockReset().mockReturnValue({
      data: { document_id: "doc-1", file_name: "book.pdf", url: "http://files/book.pdf?sig=1" },
      error: null,
    })
  })

  it("names the source and opens the reader at the cited page", () => {
    render(<SourcePanel target={TARGET} onClose={vi.fn()} />)

    expect(useDocumentFile).toHaveBeenCalledWith("doc-1")
    expect(screen.getByRole("complementary", { name: "Source" })).toHaveTextContent("book.pdf")
    expect(screen.getByText("p. 219 · Chapter 9 > Plugins")).toBeInTheDocument()
    expect(screen.getByTestId("reader")).toHaveAttribute("data-page", "238")
    expect(screen.getByRole("link", { name: /open the pdf in a new tab/i })).toHaveAttribute(
      "href",
      "http://files/book.pdf?sig=1#page=238",
    )
  })

  it("closes from the button and with Escape", async () => {
    const onClose = vi.fn()
    const user = userEvent.setup()
    render(<SourcePanel target={TARGET} onClose={onClose} />)

    await user.click(screen.getByRole("button", { name: "Close source" }))
    await user.keyboard("{Escape}")

    expect(onClose).toHaveBeenCalledTimes(2)
  })

  it("says so when the document can no longer be opened", () => {
    useDocumentFile.mockReturnValue({ data: undefined, error: new Error("Document not found") })

    render(<SourcePanel target={TARGET} onClose={vi.fn()} />)

    expect(screen.getByRole("alert")).toHaveTextContent("Document not found")
    expect(screen.queryByTestId("reader")).not.toBeInTheDocument()
  })
})
