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
  parsed_upload_pending: false,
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

  it("uploads the chosen ZIP to its document", async () => {
    const user = userEvent.setup()
    render(<ParsedZipUpload document={DOCUMENT} canManage />)

    await user.upload(fileInput(), zip())

    await waitFor(() =>
      expect(uploadMutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({ documentId: "doc-1", file: expect.any(File) }),
      ),
    )
  })

  // Nothing is remembered in the page: this is what a refresh shows.
  it.each(["awaiting_parse", "failed"])(
    "doesn't ask for the ZIP again while one is waiting to be processed (%s)",
    (status) => {
      render(<ParsedZipUpload document={{ ...DOCUMENT, status, parsed_upload_pending: true }} canManage />)

      expect(screen.getByText(/waiting to process/i)).toBeInTheDocument()
      expect(button()).not.toBeInTheDocument()
    },
  )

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
