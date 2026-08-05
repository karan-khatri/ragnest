"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, extractErrorMessage } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type AdminUser = components["schemas"]["AdminUserResponse"]
export type AdminWorkspace = components["schemas"]["AdminWorkspaceResponse"]
export type RagSettings = components["schemas"]["RagSettingsResponse"]
export type UpdateRagSettings = components["schemas"]["UpdateRagSettingsRequest"]
export type RoleChangeAuditEntry = components["schemas"]["RoleChangeAuditResponse"]

export function useAdminUsers() {
  return useQuery({
    queryKey: ["admin", "users"],
    queryFn: async (): Promise<AdminUser[]> => {
      const response = await api.GET("/api/v1/admin/users")
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load users"))
      }
      return response.data.data
    },
  })
}

export function useUpdateUser() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      userId,
      isActive,
    }: {
      userId: string
      isActive?: boolean
    }): Promise<AdminUser> => {
      const response = await api.PATCH("/api/v1/admin/users/{user_id}", {
        params: { path: { user_id: userId } },
        body: { is_active: isActive },
      })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not update user"))
      }
      return response.data.data
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "users"] })
    },
  })
}

export function useUpdateUserRole() {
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
    }): Promise<AdminUser> => {
      const response = await api.PATCH("/api/v1/admin/users/{user_id}/role", {
        params: { path: { user_id: userId } },
        body: { role, grant },
      })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not update user role"))
      }
      return response.data.data
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "users"] })
      void queryClient.invalidateQueries({ queryKey: ["admin", "audit-log"] })
    },
  })
}

export function useAuditLog() {
  return useQuery({
    queryKey: ["admin", "audit-log"],
    queryFn: async (): Promise<RoleChangeAuditEntry[]> => {
      const response = await api.GET("/api/v1/admin/audit-log")
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load audit log"))
      }
      return response.data.data
    },
  })
}

export function useAdminWorkspaces() {
  return useQuery({
    queryKey: ["admin", "workspaces"],
    queryFn: async (): Promise<AdminWorkspace[]> => {
      const response = await api.GET("/api/v1/admin/workspaces")
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load workspaces"))
      }
      return response.data.data
    },
  })
}

export function useRagSettings() {
  return useQuery({
    queryKey: ["admin", "rag-settings"],
    queryFn: async (): Promise<RagSettings> => {
      const response = await api.GET("/api/v1/admin/rag-settings")
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load RAG settings"))
      }
      return response.data.data
    },
  })
}

export function useUpdateRagSettings() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (changes: UpdateRagSettings): Promise<RagSettings> => {
      const response = await api.PATCH("/api/v1/admin/rag-settings", { body: changes })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not update RAG settings"))
      }
      return response.data.data
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "rag-settings"] })
    },
  })
}
