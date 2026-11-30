"use client"

import { CheckCircle2, Loader2, RefreshCw, TriangleAlert } from "lucide-react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { useRebuildIndexStatus, useStartRebuildIndex } from "@/features/admin/api"

/**
 * Shown on the Indexing tab. Polls the rebuild job's status every 2s while
 * a rebuild is running (and once more on mount otherwise, to catch a
 * rebuild that was started from elsewhere/another tab).
 */
export function RebuildIndexBanner() {
  const { data: status } = useRebuildIndexStatus()
  const startRebuild = useStartRebuildIndex()

  const isRunning = status?.status === "running"

  return (
    <div className="flex items-center justify-between gap-4 rounded-lg border border-border bg-muted/30 px-4 py-3">
      <div className="flex items-center gap-2.5 text-sm">
        {isRunning ? (
          <>
            <Loader2 className="size-4 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
            <span>
              Rebuilding index - {status.processed}/{status.total} processed
              {status.failed > 0 ? `, ${status.failed} failed` : ""}
            </span>
          </>
        ) : status?.status === "completed" ? (
          <>
            <CheckCircle2 className="size-4 shrink-0 text-emerald-600 dark:text-emerald-400" aria-hidden="true" />
            <span>
              Last rebuild: {status.processed}/{status.total} documents reindexed
              {status.failed > 0 ? `, ${status.failed} failed` : ""}
              {status.finished_at ? ` - ${new Date(status.finished_at).toLocaleString()}` : ""}
            </span>
          </>
        ) : status?.status === "failed" ? (
          <>
            <TriangleAlert className="size-4 shrink-0 text-destructive" aria-hidden="true" />
            <span role="alert">Last rebuild failed: {status.message}</span>
          </>
        ) : (
          <span className="text-muted-foreground">
            Rebuild the search index under the currently active indexing settings.
          </span>
        )}
      </div>

      <ConfirmDialog
        trigger={
          <Button variant="outline" size="sm" disabled={isRunning} className="shrink-0">
            <RefreshCw className="size-3.5" aria-hidden="true" />
            Rebuild Index
          </Button>
        }
        title="Rebuild the entire index?"
        description="Standard documents are re-chunked and re-embedded. Docling documents keep their chunks; their vectors are recalculated only if the embedding model changed. The current index is replaced only when the rebuild succeeds. New uploads wait until it finishes."
        confirmLabel="Rebuild Index"
        confirmVariant="default"
        onConfirm={async () => {
          try {
            await startRebuild.mutateAsync()
            toast.success("Index rebuild started")
          } catch (err) {
            toast.error(err instanceof Error ? err.message : "Could not start rebuild")
          }
        }}
      />
    </div>
  )
}
