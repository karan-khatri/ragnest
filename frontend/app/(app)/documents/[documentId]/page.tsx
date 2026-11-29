"use client"

import { useParams } from "next/navigation"
import Link from "next/link"
import { ArrowLeft, FileText } from "lucide-react"

import { Card, CardContent } from "@/components/ui/card"
import { QueryError } from "@/components/ui/query-error"
import { Skeleton } from "@/components/ui/skeleton"
import { useDocument } from "@/features/documents/api"
import { ParsedZipUpload } from "@/features/documents/parsed-zip-upload"
import { useCanManageDocument } from "@/features/documents/permissions"
import { DocumentStatusBadge } from "@/features/documents/status-badge"

export default function DocumentDetailPage() {
  const params = useParams<{ documentId: string }>()
  const { data: document, isLoading, error } = useDocument(params.documentId)
  const canManageDocument = useCanManageDocument(document?.workspace_id ?? null)

  return (
    <div className="mx-auto w-full max-w-2xl px-6 py-8">
      <Link
        href="/documents"
        className="mb-6 inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
      >
        <ArrowLeft className="size-4" aria-hidden="true" />
        Back to documents
      </Link>

      {isLoading ? (
        <div className="flex flex-col gap-3">
          <Skeleton className="h-8 w-2/3" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : error || !document ? (
        <QueryError error={error} fallback="Document not found." />
      ) : (
        <Card>
          <CardContent>
            <div className="flex items-start gap-3">
              <FileText className="mt-0.5 size-5 shrink-0 text-muted-foreground" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <h1 className="truncate text-lg font-semibold text-card-foreground">
                  {document.original_filename}
                </h1>
                <div className="mt-1.5">
                  <DocumentStatusBadge status={document.status} />
                </div>
              </div>
              <ParsedZipUpload document={document} canManage={canManageDocument(document)} />
            </div>

            <dl className="grid grid-cols-2 gap-x-4 gap-y-3 border-t border-border pt-4 text-sm">
              <dt className="text-muted-foreground">Uploaded</dt>
              <dd className="text-foreground">{new Date(document.created_at).toLocaleString()}</dd>

              <dt className="text-muted-foreground">Last updated</dt>
              <dd className="text-foreground">{new Date(document.updated_at).toLocaleString()}</dd>

              {document.chunk_count != null ? (
                <>
                  <dt className="text-muted-foreground">Chunks indexed</dt>
                  <dd className="text-foreground">{document.chunk_count}</dd>
                </>
              ) : null}

              {document.error_message ? (
                <>
                  <dt className="text-muted-foreground">Error</dt>
                  <dd className="text-destructive">{document.error_message}</dd>
                </>
              ) : null}
            </dl>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
