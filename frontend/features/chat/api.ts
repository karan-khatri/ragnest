import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, extractErrorMessage } from "@/lib/api/client"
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
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load conversations"))
      }
      return response.data.data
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
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load conversation"))
      }
      return response.data.data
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
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not create conversation"))
      }
      return response.data.data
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
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not rename conversation"))
      }
      return response.data.data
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
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load models"))
      }
      return response.data.data
    },
    staleTime: Infinity,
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
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not change the model"))
      }
      return response.data.data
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
      if (response.error) {
        throw new Error(extractErrorMessage(response.error, "Could not delete conversation"))
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["conversations"] })
    },
  })
}
