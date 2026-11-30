"use client"

import { useEffect } from "react"
import dynamic from "next/dynamic"
import { ExternalLink, X } from "lucide-react"

import { Alert } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"

import { useDocumentFile } from "./api"
import type { SourceTarget } from "./types"

// The PDF library is large and browser-only: fetched when a source is first opened.
const PdfReader = dynamic(() => import("./pdf-reader").then((module) => module.PdfReader), {
  ssr: false,
  loading: () => <Skeleton className="m-4 h-[70vh] rounded-sm" />,
})

/** The document behind a source, open at the cited passage: beside the chat on
 * wide screens, over it on narrow ones. */
export function SourcePanel({
  target,
  onClose,
}: {
  readonly target: SourceTarget
  readonly onClose: () => void
}) {
  const { data: file, error } = useDocumentFile(target.documentId)

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape" && !event.defaultPrevented) onClose()
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [onClose])

  const detail = [`p. ${target.pageLabel ?? target.page}`, target.section].filter(Boolean).join(" · ")

  return (
    <aside
      aria-label="Source"
      className="fixed inset-0 z-40 flex flex-col bg-background lg:static lg:z-auto lg:w-1/2 lg:max-w-3xl lg:shrink-0 lg:border-l lg:border-border"
    >
      <header className="flex items-start gap-2 border-b border-border px-4 py-2.5">
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-sm font-semibold text-foreground">{target.fileName}</h2>
          <p className="truncate text-xs text-muted-foreground" title={detail}>
            {detail}
          </p>
        </div>
        {file ? (
          <a
            href={`${file.url}#page=${target.page}`}
            target="_blank"
            rel="noopener noreferrer"
            aria-label="Open the PDF in a new tab"
            title="Open the PDF in a new tab"
            className="rounded-md p-1.5 text-muted-foreground hover:bg-accent hover:text-accent-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            <ExternalLink className="size-4" aria-hidden="true" />
          </a>
        ) : null}
        <Button type="button" variant="ghost" size="icon-sm" aria-label="Close source" onClick={onClose}>
          <X aria-hidden="true" />
        </Button>
      </header>

      {error ? (
        <div className="p-4">
          <Alert>
            This source can&apos;t be opened. The document may have been deleted. ({error.message})
          </Alert>
        </div>
      ) : file ? (
        // Keyed by document: another document starts a fresh reader.
        <PdfReader key={file.document_id} url={file.url} target={target} />
      ) : (
        <Skeleton className="m-4 h-[70vh] rounded-sm" />
      )}
    </aside>
  )
}
