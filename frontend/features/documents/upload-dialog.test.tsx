import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

// vi.mock() factories are hoisted above all top-level code in this file,
// including plain `const x = vi.fn()` declarations - referencing those
// directly inside a factory (not inside a lazily-invoked closure) throws a
// TDZ ReferenceError. vi.hoisted() runs before that hoisting, so it's safe.
const { presignMutateAsync, parsedMutateAsync, invalidateDocuments, uploadFileToS3 } = vi.hoisted(() => ({
  presignMutateAsync: vi.fn(),
  parsedMutateAsync: vi.fn(),
  invalidateDocuments: vi.fn(),
  uploadFileToS3: vi.fn(),
}))
vi.mock("./api", () => ({
  usePresignUploads: () => ({ mutateAsync: presignMutateAsync }),
  useInvalidateDocuments: () => invalidateDocuments,
  useUploadParsedZip: () => ({ mutateAsync: parsedMutateAsync }),
}))

vi.mock("./upload", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./upload")>()
  return { ...actual, uploadFileToS3 }
})

// eslint-disable-next-line import/first
import { useWorkspaceStore } from "@/features/workspaces/store"
// eslint-disable-next-line import/first
import { UploadDialog } from "./upload-dialog"

function pdfFile(name = "report.pdf", size = 1024): File {
  const file = new File([new Uint8Array(size)], name, { type: "application/pdf" })
  return file
}

async function openDialog() {
  render(<UploadDialog />)
  // applyAccept: false - by default userEvent.upload() silently drops any
  // file that doesn't match the input's `accept` attribute (simulating the
  // OS file picker), which would prevent ever getting a non-PDF file to the
  // component at all. The dropzone's real drag-and-drop path has no such
  // filter, so the component's own validatePdfFile() is the actual - and
  // only - defense there; these tests exercise that logic directly.
  const user = userEvent.setup({ applyAccept: false })
  // Only the trigger button matches "Upload" until the dialog content
  // mounts - the in-dialog submit button (same label) is scoped separately
  // below once it exists.
  await user.click(screen.getByRole("button", { name: /^upload$/i }))
  return user
}

function zipFile(name = "parts.zip") {
  return new File(["PK"], name, { type: "application/x-zip-compressed" })
}

function fileInput() {
  return document.querySelector('input[type="file"]') as HTMLInputElement
}

const PRESIGNED = [
  { document_id: "doc-1", file_name: "report.pdf", upload_url: "https://s3/upload", upload_fields: {} },
]

function submitButton() {
  return within(screen.getByRole("dialog")).getByRole("button", { name: /^upload(ing…)?$/i })
}

describe("UploadDialog", () => {
  beforeEach(() => {
    presignMutateAsync.mockReset()
    parsedMutateAsync.mockReset().mockResolvedValue(undefined)
    invalidateDocuments.mockReset()
    uploadFileToS3.mockReset().mockResolvedValue(undefined)
    useWorkspaceStore.setState({ activeWorkspaceId: "ws-1" })
  })

  it("queues a selected PDF and rejects a non-PDF file with an inline error", async () => {
    const user = await openDialog()
    const input = document.querySelector('input[type="file"]') as HTMLInputElement

    await user.upload(input, pdfFile())
    expect(screen.getByText("report.pdf")).toBeInTheDocument()

    const notPdf = new File(["hello"], "notes.txt", { type: "text/plain" })
    await user.upload(input, notPdf)
    expect(screen.getByText(/only pdf files are supported/i)).toBeInTheDocument()
  })

  it("presigns and uploads every queued file to the active workspace, then invalidates the document list", async () => {
    presignMutateAsync.mockResolvedValue([
      { document_id: "doc-1", file_name: "report.pdf", upload_url: "https://s3/upload", upload_fields: {} },
    ])
    const user = await openDialog()
    const input = document.querySelector('input[type="file"]') as HTMLInputElement
    await user.upload(input, pdfFile())

    await user.click(submitButton())

    await waitFor(() => expect(uploadFileToS3).toHaveBeenCalled())
    expect(presignMutateAsync).toHaveBeenCalledWith({
      workspaceId: "ws-1",
      fileNames: ["report.pdf"],
      parser: "pymupdf",
    })
    await waitFor(() => expect(invalidateDocuments).toHaveBeenCalled())
    expect(await screen.findByText(/^uploaded$/i)).toBeInTheDocument()
  })

  it("sends the Docling parser when it's chosen", async () => {
    presignMutateAsync.mockResolvedValue([
      { document_id: "doc-1", file_name: "report.pdf", upload_url: "https://s3/upload", upload_fields: {} },
    ])
    const user = await openDialog()
    await user.click(screen.getByRole("combobox", { name: /parser/i }))
    await user.click(await screen.findByRole("option", { name: /docling/i }))
    expect(screen.getByText(/add the pdf and its parsed zip together/i)).toBeInTheDocument()

    const input = document.querySelector('input[type="file"]') as HTMLInputElement
    await user.upload(input, pdfFile())
    await user.click(submitButton())

    await waitFor(() =>
      expect(presignMutateAsync).toHaveBeenCalledWith({
        workspaceId: "ws-1",
        fileNames: ["report.pdf"],
        parser: "docling",
      }),
    )
  })

  it("takes a PDF and its parsed ZIP together, choosing Docling and sending the PDF first", async () => {
    presignMutateAsync.mockResolvedValue(PRESIGNED)
    const user = await openDialog()

    await user.upload(fileInput(), [zipFile(), pdfFile()])
    expect(screen.getByRole("combobox", { name: /parser/i })).toHaveTextContent(/docling/i)
    await user.click(submitButton())

    await waitFor(() =>
      expect(parsedMutateAsync).toHaveBeenCalledWith(
        expect.objectContaining({ documentId: "doc-1", file: expect.any(File) }),
      ),
    )
    // Only the PDF is presigned as a document; the ZIP belongs to it.
    expect(presignMutateAsync).toHaveBeenCalledWith({
      workspaceId: "ws-1",
      fileNames: ["report.pdf"],
      parser: "docling",
    })
    expect(uploadFileToS3.mock.invocationCallOrder[0]).toBeLessThan(
      parsedMutateAsync.mock.invocationCallOrder[0],
    )
    expect(await screen.findAllByText(/^uploaded$/i)).toHaveLength(2)
  })

  it("does not send the ZIP if its PDF fails to upload", async () => {
    presignMutateAsync.mockResolvedValue(PRESIGNED)
    uploadFileToS3.mockRejectedValue(new Error("Upload failed (500)"))
    const user = await openDialog()

    await user.upload(fileInput(), [pdfFile(), zipFile()])
    await user.click(submitButton())

    expect(await screen.findByText(/not sent, because the pdf failed/i)).toBeInTheDocument()
    expect(parsedMutateAsync).not.toHaveBeenCalled()
  })

  it.each([
    ["it has no PDF", [zipFile()], /add the original pdf too/i],
    ["there are two PDFs", [pdfFile("a.pdf"), pdfFile("b.pdf"), zipFile()], /goes with one pdf/i],
    ["there are two ZIPs", [pdfFile(), zipFile("a.zip"), zipFile("b.zip")], /only one parsed zip/i],
  ])("blocks the upload of a ZIP when %s", async (_reason, files, message) => {
    const user = await openDialog()

    await user.upload(fileInput(), files)

    expect(screen.getByText(message)).toBeInTheDocument()
    expect(submitButton()).toBeDisabled()
  })

  it("does not start an upload when there is no active workspace", async () => {
    useWorkspaceStore.setState({ activeWorkspaceId: null })
    const user = await openDialog()
    const input = document.querySelector('input[type="file"]') as HTMLInputElement
    await user.upload(input, pdfFile())

    await user.click(submitButton())

    expect(presignMutateAsync).not.toHaveBeenCalled()
  })

  it("marks queued files as errored if the presign request itself fails", async () => {
    presignMutateAsync.mockRejectedValue(new Error("Workspace not found"))
    const user = await openDialog()
    const input = document.querySelector('input[type="file"]') as HTMLInputElement
    await user.upload(input, pdfFile())

    await user.click(submitButton())

    expect(await screen.findByText("Workspace not found")).toBeInTheDocument()
    expect(uploadFileToS3).not.toHaveBeenCalled()
  })
})
