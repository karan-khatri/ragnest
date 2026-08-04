"use client"

import { useRef, useState } from "react"
import { AlertCircle, CheckCircle2, Loader2, Upload, X } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog"
import { useWorkspaceStore } from "@/features/workspaces/store"
import { cn } from "@/lib/utils"

import { useInvalidateDocuments, usePresignUploads } from "./api"
import { MAX_UPLOAD_SIZE_MB, uploadFileToS3, validatePdfFile } from "./upload"

interface FileEntry {
  file: File
  status: "invalid" | "queued" | "uploading" | "done" | "error"
  progress: number
  error?: string
}

export function UploadDialog() {
  const [open, setOpen] = useState(false)
  const [entries, setEntries] = useState<FileEntry[]>([])
  const [isUploading, setIsUploading] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)
  const activeWorkspaceId = useWorkspaceStore((state) => state.activeWorkspaceId)
  const presignUploads = usePresignUploads()
  const invalidateDocuments = useInvalidateDocuments()

  function addFiles(fileList: FileList | File[]) {
    const newEntries: FileEntry[] = Array.from(fileList).map((file) => {
      const validationError = validatePdfFile(file)
      return {
        file,
        status: validationError ? "invalid" : "queued",
        progress: 0,
        error: validationError ?? undefined,
      }
    })
    setEntries((prev) => [...prev, ...newEntries])
  }

  function removeEntry(index: number) {
    setEntries((prev) => prev.filter((_, i) => i !== index))
  }

  function handleDrop(event: React.DragEvent<HTMLDivElement>) {
    event.preventDefault()
    if (event.dataTransfer.files.length > 0) addFiles(event.dataTransfer.files)
  }

  async function startUpload() {
    const queuedIndexes = entries
      .map((entry, index) => ({ entry, index }))
      .filter(({ entry }) => entry.status === "queued")

    if (queuedIndexes.length === 0 || !activeWorkspaceId) return

    setIsUploading(true)
    try {
      const presigned = await presignUploads.mutateAsync({
        workspaceId: activeWorkspaceId,
        fileNames: queuedIndexes.map(({ entry }) => entry.file.name),
      })

      await Promise.all(
        queuedIndexes.map(async ({ entry, index }, i) => {
          const upload = presigned[i]
          setEntries((prev) =>
            prev.map((e, ei) => (ei === index ? { ...e, status: "uploading" } : e)),
          )
          try {
            await uploadFileToS3(upload.upload_url, upload.upload_fields, entry.file, (percent) => {
              setEntries((prev) =>
                prev.map((e, ei) => (ei === index ? { ...e, progress: percent } : e)),
              )
            })
            setEntries((prev) =>
              prev.map((e, ei) => (ei === index ? { ...e, status: "done", progress: 100 } : e)),
            )
          } catch (err) {
            setEntries((prev) =>
              prev.map((e, ei) =>
                ei === index
                  ? { ...e, status: "error", error: err instanceof Error ? err.message : "Upload failed" }
                  : e,
              ),
            )
          }
        }),
      )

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
    }
  }

  const hasQueuedFiles = entries.some((e) => e.status === "queued")

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogTrigger asChild>
        <Button className="gap-2">
          <Upload className="size-4" aria-hidden="true" />
          Upload
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Upload PDFs</DialogTitle>
          <DialogDescription>
            Up to {MAX_UPLOAD_SIZE_MB}MB per file. You can select multiple files at once.
          </DialogDescription>
        </DialogHeader>

        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={handleDrop}
          onClick={() => inputRef.current?.click()}
          className="flex cursor-pointer flex-col items-center gap-2 rounded-xl border-2 border-dashed border-border px-6 py-8 text-center transition-colors hover:border-ring/50"
        >
          <Upload className="size-6 text-muted-foreground" aria-hidden="true" />
          <p className="text-sm text-muted-foreground">
            Drag and drop PDFs here, or <span className="text-primary">browse</span>
          </p>
          <input
            ref={inputRef}
            type="file"
            accept="application/pdf,.pdf"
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
                  {entry.status === "invalid" || entry.status === "error" ? (
                    <p className="flex items-center gap-1 text-xs text-destructive">
                      <AlertCircle className="size-3" aria-hidden="true" />
                      {entry.error}
                    </p>
                  ) : entry.status === "uploading" ? (
                    <div className="mt-1 h-1 w-full overflow-hidden rounded-full bg-muted">
                      <div
                        className="h-full bg-primary transition-all"
                        style={{ width: `${entry.progress}%` }}
                      />
                    </div>
                  ) : entry.status === "done" ? (
                    <p className="flex items-center gap-1 text-xs text-emerald-600 dark:text-emerald-400">
                      <CheckCircle2 className="size-3" aria-hidden="true" />
                      Uploaded
                    </p>
                  ) : null}
                </div>
                {entry.status === "queued" || entry.status === "invalid" ? (
                  <button
                    type="button"
                    onClick={() => removeEntry(index)}
                    className="shrink-0 text-muted-foreground hover:text-foreground"
                    aria-label={`Remove ${entry.file.name}`}
                  >
                    <X className="size-4" aria-hidden="true" />
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : null}

        <Button
          className="mt-4 gap-2"
          disabled={!hasQueuedFiles || isUploading}
          onClick={() => void startUpload()}
        >
          {isUploading ? (
            <>
              <Loader2 className="size-4 animate-spin" aria-hidden="true" />
              Uploading…
            </>
          ) : (
            "Upload"
          )}
        </Button>
      </DialogContent>
    </Dialog>
  )
}
