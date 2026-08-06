"use client"

import Link from "next/link"
import { FileText, Trash2 } from "lucide-react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { useAuthStore } from "@/features/auth/store"
import { useWorkspaceMembers } from "@/features/workspaces/api"
import { useWorkspaceStore } from "@/features/workspaces/store"
import { formatRelativeTime } from "@/lib/utils"

import { type DocumentStatus, useDeleteDocument, useDocuments } from "./api"
import { DocumentStatusBadge } from "./status-badge"

export function DocumentList() {
  const currentUser = useAuthStore((state) => state.user)
  const activeWorkspaceId = useWorkspaceStore((state) => state.activeWorkspaceId)
  const { data: documents, isLoading, error } = useDocuments(activeWorkspaceId)
  // Fetched once for the whole list (not per row) to know whether I can
  // delete documents I didn't upload myself in this workspace.
  const { data: members } = useWorkspaceMembers(activeWorkspaceId)
  const canDeleteAnyDocument =
    (members?.find((m) => m.user_id === currentUser?.id)?.permissions ?? []).includes(
      "workspace.documents.delete",
    )

  if (isLoading) {
    return (
      <div className="flex flex-col gap-2 p-6">
        <Skeleton className="h-12 w-full" />
        <Skeleton className="h-12 w-full" />
        <Skeleton className="h-12 w-full" />
      </div>
    )
  }

  if (error) {
    return (
      <div className="p-6">
        <p className="text-sm text-destructive">
          {error instanceof Error ? error.message : "Could not load documents."}
        </p>
      </div>
    )
  }

  if (!documents || documents.length === 0) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center px-6 py-20 text-center">
        <FileText className="mb-3 size-8 text-muted-foreground/50" aria-hidden="true" />
        <p className="text-lg font-medium text-foreground">No documents yet</p>
        <p className="mt-1 max-w-sm text-sm text-muted-foreground">
          Upload a PDF to start building your knowledge base.
        </p>
      </div>
    )
  }

  return (
    <div className="overflow-x-auto p-6">
      <table className="w-full border-collapse text-sm">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted-foreground uppercase">
            <th className="pb-2 font-medium">Name</th>
            <th className="pb-2 font-medium">Status</th>
            <th className="pb-2 font-medium">Uploaded</th>
            <th className="pb-2 font-medium" />
          </tr>
        </thead>
        <tbody>
          {documents.map((document) => (
            <DocumentRow
              key={document.id}
              document={document}
              canDelete={document.user_id === currentUser?.id || canDeleteAnyDocument}
            />
          ))}
        </tbody>
      </table>
    </div>
  )
}

function DocumentRow({
  document,
  canDelete,
}: {
  readonly document: DocumentStatus
  readonly canDelete: boolean
}) {
  const deleteDocument = useDeleteDocument()

  return (
    <tr className="border-b border-border/60 last:border-0">
      <td className="py-3 pr-4">
        <Link
          href={`/documents/${document.id}`}
          className="flex items-center gap-2 font-medium text-foreground hover:underline"
        >
          <FileText className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <span className="truncate">{document.original_filename}</span>
        </Link>
      </td>
      <td className="py-3 pr-4">
        <DocumentStatusBadge status={document.status} />
      </td>
      <td className="py-3 text-muted-foreground">{formatRelativeTime(document.created_at)}</td>
      <td className="py-3 text-right">
        {canDelete ? (
          <ConfirmDialog
            trigger={
              <Button
                variant="ghost"
                size="icon-sm"
                className="text-muted-foreground hover:text-destructive"
                aria-label={`Delete ${document.original_filename}`}
              >
                <Trash2 className="size-4" aria-hidden="true" />
              </Button>
            }
            title="Delete document?"
            description={`"${document.original_filename}" will be permanently removed from storage and search. This can't be undone.`}
            onConfirm={async () => {
              try {
                await deleteDocument.mutateAsync(document.id)
              } catch (err) {
                toast.error(err instanceof Error ? err.message : "Could not delete document")
                throw err
              }
            }}
          />
        ) : null}
      </td>
    </tr>
  )
}
