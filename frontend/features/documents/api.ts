"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type { Query } from "@tanstack/react-query"

import { api, extractErrorMessage } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type DocumentStatus = components["schemas"]["DocumentStatus"]
export type PresignedUpload = components["schemas"]["PresignedUpload"]

const ACTIVE_STATUSES = new Set(["pending", "processing"])
const POLL_INTERVAL_MS = 3000

export function useDocuments(workspaceId: string | null) {
  return useQuery({
    queryKey: ["documents", workspaceId],
    queryFn: async (): Promise<DocumentStatus[]> => {
      const response = await api.GET("/api/v1/pdfs", {
        params: { query: { workspace_id: workspaceId as string } },
      })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load documents"))
      }
      return response.data.data
    },
    enabled: workspaceId !== null,
    refetchInterval: (query: Query<DocumentStatus[]>) => {
      const hasActive = query.state.data?.some((doc) => ACTIVE_STATUSES.has(doc.status))
      return hasActive ? POLL_INTERVAL_MS : false
    },
  })
}

export function useDocument(documentId: string | null) {
  return useQuery({
    queryKey: ["documents", documentId],
    queryFn: async (): Promise<DocumentStatus> => {
      const response = await api.GET("/api/v1/pdfs/{document_id}", {
        params: { path: { document_id: documentId as string } },
      })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load document"))
      }
      return response.data.data
    },
    enabled: documentId !== null,
    refetchInterval: (query: Query<DocumentStatus>) => {
      const doc = query.state.data
      return doc && ACTIVE_STATUSES.has(doc.status) ? POLL_INTERVAL_MS : false
    },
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
        body: { workspace_id: workspaceId, file_names: fileNames },
      })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not start upload"))
      }
      return response.data.data
    },
  })
}

export function usePresignConversationUploads(conversationId: string) {
  return useMutation({
    mutationFn: async (fileNames: string[]): Promise<PresignedUpload[]> => {
      const response = await api.POST("/api/v1/conversations/{conversation_id}/pdfs/presign", {
        params: { path: { conversation_id: conversationId } },
        body: { file_names: fileNames },
      })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not start upload"))
      }
      return response.data.data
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
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load documents"))
      }
      return response.data.data
    },
    enabled: conversationId !== null,
    refetchInterval: (query: Query<DocumentStatus[]>) => {
      const hasActive = query.state.data?.some((doc) => ACTIVE_STATUSES.has(doc.status))
      return hasActive ? POLL_INTERVAL_MS : false
    },
  })
}

export function useDeleteDocument() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (documentId: string): Promise<void> => {
      const response = await api.DELETE("/api/v1/pdfs/{document_id}", {
        params: { path: { document_id: documentId } },
      })
      if (response.error) {
        throw new Error(extractErrorMessage(response.error, "Could not delete document"))
      }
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
