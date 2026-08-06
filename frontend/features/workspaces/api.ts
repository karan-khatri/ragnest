"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap, unwrapVoid } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type Workspace = components["schemas"]["WorkspaceResponse"]
export type WorkspaceMember = components["schemas"]["MembershipResponse"]

export function useWorkspaces() {
  return useQuery({
    queryKey: ["workspaces"],
    queryFn: async (): Promise<Workspace[]> => {
      const response = await api.GET("/api/v1/workspaces")
      return unwrap(response, "Could not load workspaces")
    },
  })
}

export function useCreateWorkspace() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (name: string): Promise<Workspace> => {
      const response = await api.POST("/api/v1/workspaces", { body: { name } })
      return unwrap(response, "Could not create workspace")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["workspaces"] })
    },
  })
}

export function useRenameWorkspace() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({ workspaceId, name }: { workspaceId: string; name: string }): Promise<Workspace> => {
      const response = await api.PATCH("/api/v1/workspaces/{workspace_id}", {
        params: { path: { workspace_id: workspaceId } },
        body: { name },
      })
      return unwrap(response, "Could not rename workspace")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["workspaces"] })
    },
  })
}

export function useDeleteWorkspace() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (workspaceId: string): Promise<void> => {
      const response = await api.DELETE("/api/v1/workspaces/{workspace_id}", {
        params: { path: { workspace_id: workspaceId } },
      })
      unwrapVoid(response, "Could not delete workspace")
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
      return unwrap(response, "Could not load members")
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
      return unwrap(response, "Could not add member")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["workspaces", workspaceId, "members"] })
    },
  })
}

export function useUpdateMemberRole(workspaceId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      userId,
      role,
      grant,
    }: {
      userId: string
      role: string
      grant: boolean
    }): Promise<void> => {
      const response = await api.PATCH("/api/v1/workspaces/{workspace_id}/members/{target_user_id}/role", {
        params: { path: { workspace_id: workspaceId, target_user_id: userId } },
        body: { role, grant },
      })
      unwrapVoid(response, "Could not update member role")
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
      unwrapVoid(response, "Could not remove member")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["workspaces", workspaceId, "members"] })
    },
  })
}
