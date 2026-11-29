"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { Query } from "@tanstack/react-query"

import { api, unwrap, unwrapVoid } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

import { uploadFileToS3 } from "./upload"

export type DocumentStatus = components["schemas"]["DocumentStatus"]
export type PresignedUpload = components["schemas"]["PresignedUpload"]
export type Parser = components["schemas"]["PresignRequest"]["parser"]

// "awaiting_parse" counts: a ZIP sent along with its PDF moves the document on
// without any further action on this page.
const ACTIVE_STATUSES = new Set(["pending", "awaiting_parse", "processing"])
const POLL_INTERVAL_MS = 3000

// Parsed ZIPs sent this session that the worker hasn't picked up yet:
// document id -> its updated_at at the time. A retried document still reads
// "failed", which on its own wouldn't keep the polling going.
const awaitingPickup = new Map<string, string>()

function isInFlight(doc: DocumentStatus): boolean {
  const sentAt = awaitingPickup.get(doc.id)
  if (sentAt === doc.updated_at) return true
  if (sentAt !== undefined) awaitingPickup.delete(doc.id)
  return ACTIVE_STATUSES.has(doc.status)
}

/** Polls every 3s as long as at least one document in the query's data is
 * still in flight - shared by every document-list-shaped query
 * below (useDocuments, useDocument, useConversationDocuments), which all
 * need the exact same "stop once nothing's left in flight" behavior. */
function pollWhileActive<T extends DocumentStatus | DocumentStatus[]>(query: Query<T>): number | false {
  const data = query.state.data
  const hasActive = Array.isArray(data) ? data.some(isInFlight) : data !== undefined && isInFlight(data)
  return hasActive ? POLL_INTERVAL_MS : false
}

export function useDocuments(workspaceId: string | null) {
  return useQuery({
    queryKey: ["documents", workspaceId],
    queryFn: async (): Promise<DocumentStatus[]> => {
      const response = await api.GET("/api/v1/pdfs", {
        params: { query: { workspace_id: workspaceId as string } },
      })
      return unwrap(response, "Could not load documents")
    },
    enabled: workspaceId !== null,
    refetchInterval: pollWhileActive,
  })
}

export function useDocument(documentId: string | null) {
  return useQuery({
    queryKey: ["documents", documentId],
    queryFn: async (): Promise<DocumentStatus> => {
      const response = await api.GET("/api/v1/pdfs/{document_id}", {
        params: { path: { document_id: documentId as string } },
      })
      return unwrap(response, "Could not load document")
    },
    enabled: documentId !== null,
    refetchInterval: pollWhileActive,
  })
}

export function usePresignUploads() {
  return useMutation({
    mutationFn: async ({
      workspaceId,
      fileNames,
      parser,
    }: {
      workspaceId: string
      fileNames: string[]
      parser: Parser
    }): Promise<PresignedUpload[]> => {
      const response = await api.POST("/api/v1/pdfs/presign", {
        body: { workspace_id: workspaceId, file_names: fileNames, parser },
      })
      return unwrap(response, "Could not start upload")
    },
  })
}

export function usePresignConversationUploads(conversationId: string) {
  return useMutation({
    mutationFn: async (fileNames: string[]): Promise<PresignedUpload[]> => {
      const response = await api.POST("/api/v1/conversations/{conversation_id}/pdfs/presign", {
        params: { path: { conversation_id: conversationId } },
        body: { file_names: fileNames, parser: "pymupdf" },
      })
      return unwrap(response, "Could not start upload")
    },
  })
}

export function useUploadParsedZip() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      documentId,
      file,
      onProgress,
    }: {
      documentId: string
      file: File
      /** The document's updated_at, when retrying one that already exists. */
      updatedAt?: string
      onProgress?: (percent: number) => void
    }): Promise<void> => {
      const response = await api.POST("/api/v1/pdfs/{document_id}/parsed/presign", {
        params: { path: { document_id: documentId } },
      })
      const upload = unwrap(response, "Could not start upload")
      await uploadFileToS3(upload.upload_url, upload.upload_fields, file, onProgress)
    },
    onSuccess: (_data, { documentId, updatedAt }) => {
      if (updatedAt !== undefined) awaitingPickup.set(documentId, updatedAt)
      void queryClient.invalidateQueries({ queryKey: ["documents"] })
    },
  })
}

export function useConversationDocuments(conversationId: string | null) {
  return useQuery({
    queryKey: ["conversation-documents", conversationId],
    queryFn: async (): Promise<DocumentStatus[]> => {
      const response = await api.GET("/api/v1/conversations/{conversation_id}/pdfs", {
        params: { path: { conversation_id: conversationId as string } },
      })
      return unwrap(response, "Could not load documents")
    },
    enabled: conversationId !== null,
    refetchInterval: pollWhileActive,
  })
}

export function useDeleteDocument() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (documentId: string): Promise<void> => {
      const response = await api.DELETE("/api/v1/pdfs/{document_id}", {
        params: { path: { document_id: documentId } },
      })
      unwrapVoid(response, "Could not delete document")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["documents"] })
      void queryClient.invalidateQueries({ queryKey: ["conversation-documents"] })
    },
  })
}

export function useInvalidateDocuments() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: ["documents"] })
}

export function useInvalidateConversationDocuments(conversationId: string) {
  const queryClient = useQueryClient()
  return () =>
    queryClient.invalidateQueries({ queryKey: ["conversation-documents", conversationId] })
}
