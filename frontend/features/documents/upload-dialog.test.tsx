import { render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, describe, expect, it, vi } from "vitest"

// vi.mock() factories are hoisted above all top-level code in this file,
// including plain `const x = vi.fn()` declarations - referencing those
// directly inside a factory (not inside a lazily-invoked closure) throws a
// TDZ ReferenceError. vi.hoisted() runs before that hoisting, so it's safe.
const { presignMutateAsync, invalidateDocuments, uploadFileToS3 } = vi.hoisted(() => ({
  presignMutateAsync: vi.fn(),
  invalidateDocuments: vi.fn(),
  uploadFileToS3: vi.fn(),
}))
vi.mock("./api", () => ({
  usePresignUploads: () => ({ mutateAsync: presignMutateAsync }),
  useInvalidateDocuments: () => invalidateDocuments,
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

function submitButton() {
  return within(screen.getByRole("dialog")).getByRole("button", { name: /^upload(ing…)?$/i })
}

describe("UploadDialog", () => {
  beforeEach(() => {
    presignMutateAsync.mockReset()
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
    })
    await waitFor(() => expect(invalidateDocuments).toHaveBeenCalled())
    expect(await screen.findByText(/uploaded/i)).toBeInTheDocument()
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
