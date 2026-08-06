"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, extractErrorMessage } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type AdminUser = components["schemas"]["AdminUserResponse"]
export type AdminWorkspace = components["schemas"]["AdminWorkspaceResponse"]
export type RagSettings = components["schemas"]["RagSettingsResponse"]
export type UpdateRagSettings = components["schemas"]["UpdateRagSettingsRequest"]
export type RoleChangeAuditEntry = components["schemas"]["RoleChangeAuditResponse"]
export type Permission = components["schemas"]["PermissionResponse"]
export type Role = components["schemas"]["RoleResponse"]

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

export function usePermissions() {
  return useQuery({
    queryKey: ["admin", "permissions"],
    queryFn: async (): Promise<Permission[]> => {
      const response = await api.GET("/api/v1/admin/permissions")
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load permissions"))
      }
      return response.data.data
    },
    staleTime: Infinity,
  })
}

export function useRoles() {
  return useQuery({
    queryKey: ["admin", "roles"],
    queryFn: async (): Promise<Role[]> => {
      const response = await api.GET("/api/v1/admin/roles")
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not load roles"))
      }
      return response.data.data
    },
  })
}

export function useCreateRole() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (payload: {
      name: string
      scope: string
      rank: number
      permissions: string[]
    }): Promise<Role> => {
      const response = await api.POST("/api/v1/admin/roles", { body: payload })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not create role"))
      }
      return response.data.data
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "roles"] })
    },
  })
}

export function useUpdateRole() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      roleId,
      name,
      rank,
    }: {
      roleId: string
      name?: string
      rank?: number
    }): Promise<Role> => {
      const response = await api.PATCH("/api/v1/admin/roles/{role_id}", {
        params: { path: { role_id: roleId } },
        body: { name, rank },
      })
      if (response.error || !response.data?.data) {
        throw new Error(extractErrorMessage(response.error, "Could not update role"))
      }
      return response.data.data
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "roles"] })
    },
  })
}

export function useDeleteRole() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (roleId: string): Promise<void> => {
      const response = await api.DELETE("/api/v1/admin/roles/{role_id}", {
        params: { path: { role_id: roleId } },
      })
      if (response.error) {
        throw new Error(extractErrorMessage(response.error, "Could not delete role"))
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "roles"] })
    },
  })
}

export function useUpdateRolePermission() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      roleId,
      permission,
      grant,
    }: {
      roleId: string
      permission: string
      grant: boolean
    }): Promise<void> => {
      const response = await api.PATCH("/api/v1/admin/roles/{role_id}/permissions", {
        params: { path: { role_id: roleId } },
        body: { permission, grant },
      })
      if (response.error) {
        throw new Error(extractErrorMessage(response.error, "Could not update role permissions"))
      }
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "roles"] })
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
