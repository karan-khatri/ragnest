"use client"

import { useRef, useState } from "react"
import { FileArchive } from "lucide-react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"

import { type DocumentStatus, useUploadParsedZip } from "./api"
import { validateParsedZip } from "./upload"

// Mirrors the backend's PARSED_UPLOAD_ALLOWED_STATUSES (services/documents.py).
const ACCEPTING_STATUSES = new Set(["awaiting_parse", "failed"])

/** The second step for a Docling document: supply the ZIP of parsed JSON.
 * Renders nothing unless this document is waiting for one (or failed, so it
 * can be retried) and the current user is allowed to provide it. */
export function ParsedZipUpload({
  document,
  canManage,
}: {
  readonly document: DocumentStatus
  readonly canManage: boolean
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const upload = useUploadParsedZip()
  const [progress, setProgress] = useState<number | null>(null)
  // The document's updated_at when its ZIP was sent. Until that changes the
  // worker hasn't picked it up yet, so don't offer to send it again.
  const [sentAt, setSentAt] = useState<string | null>(null)

  if (!canManage || document.parser !== "docling" || !ACCEPTING_STATUSES.has(document.status)) {
    return null
  }

  if (sentAt === document.updated_at) {
    return <span className="text-xs text-muted-foreground">ZIP uploaded, waiting to process</span>
  }

  async function handleFile(file: File) {
    const invalid = validateParsedZip(file)
    if (invalid) {
      toast.error(invalid)
      return
    }

    setProgress(0)
    try {
      await upload.mutateAsync({
        documentId: document.id,
        updatedAt: document.updated_at,
        file,
        onProgress: setProgress,
      })
      setSentAt(document.updated_at)
      toast.success("Parsed ZIP uploaded - processing will start shortly")
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not upload the parsed ZIP")
    } finally {
      setProgress(null)
    }
  }

  return (
    <>
      <Button
        type="button"
        variant="outline"
        size="sm"
        loading={progress !== null}
        loadingText={`Uploading ${progress ?? 0}%`}
        onClick={() => inputRef.current?.click()}
        aria-label={`Upload parsed ZIP for ${document.original_filename}`}
      >
        <FileArchive className="size-3.5" aria-hidden="true" />
        Upload parsed ZIP
      </Button>
      <input
        ref={inputRef}
        type="file"
        accept=".zip,application/zip"
        className="hidden"
        data-testid={`parsed-zip-input-${document.id}`}
        onChange={(e) => {
          const file = e.target.files?.[0]
          if (file) void handleFile(file)
          e.target.value = ""
        }}
      />
    </>
  )
}
