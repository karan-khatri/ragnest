import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

const { uploadMutateAsync, toastError } = vi.hoisted(() => ({
  uploadMutateAsync: vi.fn(),
  toastError: vi.fn(),
}))
vi.mock("./api", () => ({
  useUploadParsedZip: () => ({ mutateAsync: uploadMutateAsync }),
}))
vi.mock("sonner", () => ({ toast: { error: toastError, success: vi.fn() } }))

// eslint-disable-next-line import/first
import { ParsedZipUpload } from "./parsed-zip-upload"

const DOCUMENT = {
  id: "doc-1",
  workspace_id: "ws-1",
  user_id: "user-1",
  conversation_id: null,
  original_filename: "book.pdf",
  status: "awaiting_parse",
  parser: "docling",
  error_message: null,
  chunk_count: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
}

const button = () => screen.queryByRole("button", { name: /upload parsed zip for book\.pdf/i })
const fileInput = () => screen.getByTestId("parsed-zip-input-doc-1")
const zip = (name = "parts.zip") => new File(["PK"], name, { type: "application/zip" })

describe("ParsedZipUpload", () => {
  beforeEach(() => {
    uploadMutateAsync.mockReset().mockResolvedValue(undefined)
    toastError.mockReset()
  })

  it.each(["awaiting_parse", "failed"])("is offered for a Docling document that is %s", (status) => {
    render(<ParsedZipUpload document={{ ...DOCUMENT, status }} canManage />)

    expect(button()).toBeInTheDocument()
  })

  it.each([
    ["the user may not manage it", { canManage: false, document: DOCUMENT }],
    ["it isn't a Docling document", { canManage: true, document: { ...DOCUMENT, parser: "pymupdf", status: "failed" } }],
    ["it is already processing", { canManage: true, document: { ...DOCUMENT, status: "processing" } }],
    ["it is completed", { canManage: true, document: { ...DOCUMENT, status: "completed" } }],
  ])("is hidden when %s", (_reason, props) => {
    render(<ParsedZipUpload {...props} />)

    expect(button()).not.toBeInTheDocument()
  })

  it("uploads the chosen ZIP once, then waits for the document to change", async () => {
    const user = userEvent.setup()
    const { rerender } = render(<ParsedZipUpload document={DOCUMENT} canManage />)

    await user.upload(fileInput(), zip())

    await waitFor(() => expect(screen.getByText(/waiting to process/i)).toBeInTheDocument())
    expect(uploadMutateAsync).toHaveBeenCalledWith(
      expect.objectContaining({
        documentId: "doc-1",
        updatedAt: DOCUMENT.updated_at,
        file: expect.any(File),
      }),
    )
    expect(button()).not.toBeInTheDocument()

    // The worker picked it up and it failed: a retry must be offered again.
    rerender(
      <ParsedZipUpload
        document={{ ...DOCUMENT, status: "failed", updated_at: "2026-01-01T00:01:00Z" }}
        canManage
      />,
    )
    expect(button()).toBeInTheDocument()
  })

  it("rejects a file that isn't a ZIP", async () => {
    const user = userEvent.setup({ applyAccept: false })
    render(<ParsedZipUpload document={DOCUMENT} canManage />)

    await user.upload(fileInput(), zip("parts.json"))

    expect(toastError).toHaveBeenCalledWith("Only ZIP files are supported.")
    expect(uploadMutateAsync).not.toHaveBeenCalled()
  })

  it("shows the backend's message and offers a retry when the upload fails", async () => {
    uploadMutateAsync.mockRejectedValue(new Error("This document is not a Docling document"))
    const user = userEvent.setup()
    render(<ParsedZipUpload document={DOCUMENT} canManage />)

    await user.upload(fileInput(), zip())

    await waitFor(() => expect(toastError).toHaveBeenCalledWith("This document is not a Docling document"))
    expect(button()).toBeInTheDocument()
  })
})
