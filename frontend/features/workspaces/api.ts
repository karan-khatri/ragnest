"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, extractErrorMessage } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type Workspace = components["schemas"]["WorkspaceResponse"]
export type WorkspaceMember = components["schemas"]["MembershipResponse"]

export function useWorkspaces() {
  return useQuery({
    queryKey: ["workspaces"],
    queryFn: async (): Promise<Workspace[]> => {
      const response = await api.GET("/api/v1/workspaces")
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load workspaces"))
      }
      return response.data.data
    },
  })
}

export function useCreateWorkspace() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (name: string): Promise<Workspace> => {
      const response = await api.POST("/api/v1/workspaces", { body: { name } })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not create workspace"))
      }
      return response.data.data
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["workspaces"] })
    },
  })
}

export function useWorkspaceMembers(workspaceId: string | null) {
  return useQuery({
    queryKey: ["workspaces", workspaceId, "members"],
    queryFn: async (): Promise<WorkspaceMember[]> => {
      const response = await api.GET("/api/v1/workspaces/{workspace_id}/members", {
        params: { path: { workspace_id: workspaceId as string } },
      })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load members"))
      }
      return response.data.data
    },
    enabled: workspaceId !== null,
  })
}

export function useAddMember(workspaceId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (email: string): Promise<WorkspaceMember> => {
      const response = await api.POST("/api/v1/workspaces/{workspace_id}/members", {
        params: { path: { workspace_id: workspaceId } },
        body: { email },
      })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not add member"))
      }
      return response.data.data
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["workspaces", workspaceId, "members"] })
    },
  })
}

export function useRemoveMember(workspaceId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (userId: string): Promise<void> => {
      const response = await api.DELETE("/api/v1/workspaces/{workspace_id}/members/{target_user_id}", {
        params: { path: { workspace_id: workspaceId, target_user_id: userId } },
      })
      if (response.error) {
        throw new Error(extractErrorMessage(response.error, "Could not remove member"))
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["workspaces", workspaceId, "members"] })
    },
  })
}
