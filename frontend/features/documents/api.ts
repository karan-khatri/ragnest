"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { Query } from "@tanstack/react-query"

import { api, unwrap, unwrapVoid } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type DocumentStatus = components["schemas"]["DocumentStatus"]
export type PresignedUpload = components["schemas"]["PresignedUpload"]

const ACTIVE_STATUSES = new Set(["pending", "processing"])
const POLL_INTERVAL_MS = 3000

/** Polls every 3s as long as at least one document in the query's data is
 * still pending/processing - shared by every document-list-shaped query
 * below (useDocuments, useDocument, useConversationDocuments), which all
 * need the exact same "stop once nothing's left in flight" behavior. */
function pollWhileActive<T extends DocumentStatus | DocumentStatus[]>(query: Query<T>): number | false {
  const data = query.state.data
  const hasActive = Array.isArray(data)
    ? data.some((doc) => ACTIVE_STATUSES.has(doc.status))
    : data !== undefined && ACTIVE_STATUSES.has(data.status)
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
    }: {
      workspaceId: string
      fileNames: string[]
    }): Promise<PresignedUpload[]> => {
      const response = await api.POST("/api/v1/pdfs/presign", {
        body: { workspace_id: workspaceId, file_names: fileNames, parser: "pymupdf" },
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
