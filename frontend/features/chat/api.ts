import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap, unwrapVoid } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type Conversation = components["schemas"]["ConversationResponse"]
export type ConversationDetail = components["schemas"]["ConversationDetail"]
export type Message = components["schemas"]["MessageResponse"]
export type Citation = components["schemas"]["Citation"]
export type LLMModelOption = components["schemas"]["LLMModelOption"]

export function useConversations() {
  return useQuery({
    queryKey: ["conversations"],
    queryFn: async () => {
      const response = await api.GET("/api/v1/conversations")
      return unwrap(response, "Could not load conversations")
    },
  })
}

export function useConversation(conversationId: string | null) {
  return useQuery({
    queryKey: ["conversations", conversationId],
    queryFn: async () => {
      const response = await api.GET("/api/v1/conversations/{conversation_id}", {
        params: { path: { conversation_id: conversationId as string } },
      })
      return unwrap(response, "Could not load conversation")
    },
    enabled: conversationId !== null,
  })
}

export function useCreateConversation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (workspaceId: string) => {
      const response = await api.POST("/api/v1/conversations", {
        body: { workspace_id: workspaceId },
      })
      return unwrap(response, "Could not create conversation")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["conversations"] })
    },
  })
}

export function useRenameConversation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ conversationId, title }: { conversationId: string; title: string }) => {
      const response = await api.PATCH("/api/v1/conversations/{conversation_id}", {
        params: { path: { conversation_id: conversationId } },
        body: { title },
      })
      return unwrap(response, "Could not rename conversation")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["conversations"] })
    },
  })
}

export function useLlmModels() {
  return useQuery({
    queryKey: ["llm-models"],
    queryFn: async (): Promise<LLMModelOption[]> => {
      const response = await api.GET("/api/v1/llm-models")
      return unwrap(response, "Could not load models")
    },
    // No staleTime override - this list is admin-editable (see the
    // /admin/model-providers CRUD in features/admin/api.ts), unlike
    // permissions/roles, which really are effectively static. A stale
    // Infinity cache here would mean a newly-added or deactivated model
    // never appears/disappears from the chat picker without a full reload.
  })
}

export function useUpdateConversationModel() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      conversationId,
      llmProvider,
      llmModel,
    }: {
      conversationId: string
      llmProvider: string | null
      llmModel: string | null
    }) => {
      const response = await api.PATCH("/api/v1/conversations/{conversation_id}", {
        params: { path: { conversation_id: conversationId } },
        body: { llm_provider: llmProvider, llm_model: llmModel },
      })
      return unwrap(response, "Could not change the model")
    },
    onSuccess: (_data, { conversationId }) => {
      void queryClient.invalidateQueries({ queryKey: ["conversations", conversationId] })
    },
  })
}

export function useDeleteConversation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (conversationId: string): Promise<void> => {
      const response = await api.DELETE("/api/v1/conversations/{conversation_id}", {
        params: { path: { conversation_id: conversationId } },
      })
      unwrapVoid(response, "Could not delete conversation")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["conversations"] })
    },
  })
}
