"use client"

import { useRef, useState } from "react"
import { AlertCircle, CheckCircle2, Upload, X } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { Progress } from "@/components/ui/progress"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { useWorkspaceStore } from "@/features/workspaces/store"

import { type Parser, useInvalidateDocuments, usePresignUploads, useUploadParsedZip } from "./api"
import { isZipFile, MAX_UPLOAD_SIZE_MB, uploadFileToS3, validatePdfFile, validateParsedZip } from "./upload"

const PARSERS: { value: Parser; label: string; description: string }[] = [
  { value: "pymupdf", label: "Standard", description: "The PDF is processed as soon as it's uploaded." },
  {
    value: "docling",
    label: "Docling (parsed ZIP)",
    description:
      "For large or complex documents parsed with Docling outside the app. Add the PDF and its parsed ZIP together, or add the PDF now and upload the ZIP from the document list later.",
  },
]

interface FileEntry {
  file: File
  status: "queued" | "uploading" | "done" | "error"
  progress: number
  error?: string
}

/** Why a queued file can't be uploaded as things stand, or null. Worked out on
 * each render because it depends on the parser and on the other files. */
function queuedProblem(entry: FileEntry, entries: FileEntry[], parser: Parser): string | null {
  if (!isZipFile(entry.file)) return validatePdfFile(entry.file)
  if (parser !== "docling") return "Set the parser to Docling to upload a parsed ZIP."

  const invalid = validateParsedZip(entry.file)
  if (invalid) return invalid
  const queued = entries.filter((e) => e.status === "queued")
  if (queued.find((e) => isZipFile(e.file)) !== entry) return "Only one parsed ZIP per upload."
  const pdfs = queued.filter((e) => !isZipFile(e.file) && validatePdfFile(e.file) === null)
  if (pdfs.length === 0) {
    return "Add the original PDF too. If it's already uploaded, use “Upload parsed ZIP” on its row."
  }
  if (pdfs.length > 1) return "A parsed ZIP goes with one PDF. Remove the other PDFs."
  return null
}

export function UploadDialog() {
  const [open, setOpen] = useState(false)
  const [entries, setEntries] = useState<FileEntry[]>([])
  const [isUploading, setIsUploading] = useState(false)
  const [parser, setParser] = useState<Parser>("pymupdf")
  const inputRef = useRef<HTMLInputElement>(null)
  const activeWorkspaceId = useWorkspaceStore((state) => state.activeWorkspaceId)
  const presignUploads = usePresignUploads()
  const invalidateDocuments = useInvalidateDocuments()
  const uploadParsedZip = useUploadParsedZip()

  function addFiles(fileList: FileList | File[]) {
    const files = Array.from(fileList)
    // A ZIP only means one thing here, so select its parser rather than reject it.
    if (files.some(isZipFile)) setParser("docling")
    const newEntries: FileEntry[] = files.map((file) => ({ file, status: "queued", progress: 0 }))
    setEntries((prev) => [...prev, ...newEntries])
  }

  function updateEntry(index: number, changes: Partial<FileEntry>) {
    setEntries((prev) => prev.map((e, i) => (i === index ? { ...e, ...changes } : e)))
  }

  /** Sends one file, tracking its row. Resolves false if it failed. */
  async function send(index: number, upload: (onProgress: (percent: number) => void) => Promise<void>) {
    updateEntry(index, { status: "uploading" })
    try {
      await upload((progress) => updateEntry(index, { progress }))
      updateEntry(index, { status: "done", progress: 100 })
      return true
    } catch (err) {
      updateEntry(index, { status: "error", error: err instanceof Error ? err.message : "Upload failed" })
      return false
    }
  }

  function removeEntry(index: number) {
    setEntries((prev) => prev.filter((_, i) => i !== index))
  }

  function handleDrop(event: React.DragEvent<HTMLDivElement>) {
    event.preventDefault()
    if (event.dataTransfer.files.length > 0) addFiles(event.dataTransfer.files)
  }

  async function startUpload() {
    const ready = entries
      .map((entry, index) => ({ entry, index }))
      .filter(({ entry }) => entry.status === "queued" && !queuedProblem(entry, entries, parser))
    const pdfs = ready.filter(({ entry }) => !isZipFile(entry.file))
    const zip = ready.find(({ entry }) => isZipFile(entry.file))

    if (pdfs.length === 0 || !activeWorkspaceId) return

    setIsUploading(true)
    try {
      const presigned = await presignUploads.mutateAsync({
        workspaceId: activeWorkspaceId,
        fileNames: pdfs.map(({ entry }) => entry.file.name),
        parser,
      })

      const sent = await Promise.all(
        pdfs.map(({ entry, index }, i) =>
          send(index, (onProgress) =>
            uploadFileToS3(presigned[i].upload_url, presigned[i].upload_fields, entry.file, onProgress),
          ),
        ),
      )

      // The ZIP goes second: processing it needs the PDF to be in storage.
      if (zip) {
        if (sent[0]) {
          await send(zip.index, (onProgress) =>
            uploadParsedZip.mutateAsync({
              documentId: presigned[0].document_id,
              file: zip.entry.file,
              onProgress,
            }),
          )
        } else {
          updateEntry(zip.index, { status: "error", error: "Not sent, because the PDF failed to upload." })
        }
      }

      invalidateDocuments()
    } catch (err) {
      // Presign itself failed - mark all queued files as errored.
      setEntries((prev) =>
        prev.map((e) =>
          e.status === "queued" || e.status === "uploading"
            ? { ...e, status: "error", error: err instanceof Error ? err.message : "Could not start upload" }
            : e,
        ),
      )
    } finally {
      setIsUploading(false)
    }
  }

  function handleOpenChange(next: boolean) {
    setOpen(next)
    if (!next) {
      setEntries([])
      setParser("pymupdf")
    }
  }

  const problems = entries.map((e) => (e.status === "queued" ? queuedProblem(e, entries, parser) : null))
  // A ZIP that can't go blocks the upload: sending just the PDF would silently
  // leave the ZIP behind.
  const blockedZip = entries.some((e, i) => problems[i] !== null && isZipFile(e.file))
  const canUpload =
    !blockedZip && entries.some((e, i) => e.status === "queued" && problems[i] === null)
  const selectedParser = PARSERS.find((option) => option.value === parser) ?? PARSERS[0]

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogTrigger
        render={
          <Button className="gap-2">
            <Upload className="size-4" aria-hidden="true" />
            Upload
          </Button>
        }
      />
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Upload documents</DialogTitle>
          <DialogDescription>
            Up to {MAX_UPLOAD_SIZE_MB}MB per file. You can select multiple files at once.
          </DialogDescription>
        </DialogHeader>

        <div className="mb-3 flex flex-col gap-1.5">
          <span id="parser-label" className="text-sm font-medium text-foreground">
            Parser
          </span>
          <Select
            items={PARSERS.map(({ value, label }) => ({ value, label }))}
            value={parser}
            onValueChange={(v) => (v === "pymupdf" || v === "docling") && setParser(v)}
          >
            <SelectTrigger aria-labelledby="parser-label" disabled={isUploading}>
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {PARSERS.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  {option.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-xs text-muted-foreground">{selectedParser.description}</p>
        </div>

        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={handleDrop}
          onClick={() => inputRef.current?.click()}
          className="flex cursor-pointer flex-col items-center gap-2 rounded-xl border-2 border-dashed border-border px-6 py-8 text-center transition-colors hover:border-ring/50"
        >
          <Upload className="size-6 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm text-muted-foreground">
            {parser === "docling" ? "Drag and drop the PDF and its parsed ZIP here" : "Drag and drop PDFs here"}, or{" "}
            <span className="text-primary">browse</span>
          </p>
          <input
            ref={inputRef}
            type="file"
            accept="application/pdf,.pdf,.zip,application/zip"
            multiple
            className="hidden"
            onChange={(e) => {
              if (e.target.files) addFiles(e.target.files)
              e.target.value = ""
            }}
          />
        </div>

        {entries.length > 0 ? (
          <ul className="mt-4 flex max-h-60 flex-col gap-2 overflow-y-auto">
            {entries.map((entry, index) => (
              <li
                key={`${entry.file.name}-${index}`}
                className="flex items-center gap-2 rounded-lg border border-border px-3 py-2 text-sm"
              >
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium text-foreground">{entry.file.name}</p>
                  {problems[index] || entry.status === "error" ? (
                    <p className="flex items-center gap-1 text-xs text-destructive">
                      <AlertCircle className="size-3 shrink-0" aria-hidden="true" />
                      {problems[index] ?? entry.error}
                    </p>
                  ) : entry.status === "uploading" ? (
                    <Progress value={entry.progress} className="mt-1" />
                  ) : entry.status === "done" ? (
                    <p className="flex items-center gap-1 text-xs text-emerald-600 dark:text-emerald-400">
                      <CheckCircle2 className="size-3" aria-hidden="true" />
                      Uploaded
                    </p>
                  ) : null}
                </div>
                {entry.status === "queued" ? (
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-xs"
                    onClick={() => removeEntry(index)}
                    aria-label={`Remove ${entry.file.name}`}
                  >
                    <X aria-hidden="true" />
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}

        <Button
          className="mt-4 gap-2"
          disabled={!canUpload}
          loading={isUploading}
          loadingText="Uploading…"
          onClick={() => void startUpload()}
        >
          Upload
        </Button>
      </DialogContent>
    </Dialog>
  )
}
