"use client"

import Link from "next/link"
import { FileText, Trash2 } from "lucide-react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { QueryError } from "@/components/ui/query-error"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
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
        <QueryError error={error} fallback="Could not load documents." />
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
    <div className="p-6">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Name</TableHead>
            <TableHead>Status</TableHead>
            <TableHead>Uploaded</TableHead>
            <TableHead />
          </TableRow>
        </TableHeader>
        <TableBody>
          {documents.map((document) => (
            <DocumentRow
              key={document.id}
              document={document}
              canDelete={document.user_id === currentUser?.id || canDeleteAnyDocument}
            />
          ))}
        </TableBody>
      </Table>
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
    <TableRow>
      <TableCell>
        <Link
          href={`/documents/${document.id}`}
          className="flex items-center gap-2 font-medium text-foreground hover:underline"
        >
          <FileText className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <span className="truncate">{document.original_filename}</span>
        </Link>
      </TableCell>
      <TableCell>
        <DocumentStatusBadge status={document.status} />
      </TableCell>
      <TableCell className="text-muted-foreground">{formatRelativeTime(document.created_at)}</TableCell>
      <TableCell className="text-right">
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
      </TableCell>
    </TableRow>
  )
}
