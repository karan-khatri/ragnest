"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, unwrap, unwrapVoid } from "@/lib/api/client"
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
      return unwrap(response, "Could not load users")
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
      return unwrap(response, "Could not update user")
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
      return unwrap(response, "Could not update user role")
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
      return unwrap(response, "Could not load audit log")
    },
  })
}

export function usePermissions() {
  return useQuery({
    queryKey: ["admin", "permissions"],
    queryFn: async (): Promise<Permission[]> => {
      const response = await api.GET("/api/v1/admin/permissions")
      return unwrap(response, "Could not load permissions")
    },
    staleTime: Infinity,
  })
}

export function useRoles() {
  return useQuery({
    queryKey: ["admin", "roles"],
    queryFn: async (): Promise<Role[]> => {
      const response = await api.GET("/api/v1/admin/roles")
      return unwrap(response, "Could not load roles")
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
      return unwrap(response, "Could not create role")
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
      return unwrap(response, "Could not update role")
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
      unwrapVoid(response, "Could not delete role")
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
      unwrapVoid(response, "Could not update role permissions")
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
      return unwrap(response, "Could not load workspaces")
    },
  })
}

export function useRagSettings() {
  return useQuery({
    queryKey: ["admin", "rag-settings"],
    queryFn: async (): Promise<RagSettings> => {
      const response = await api.GET("/api/v1/admin/rag-settings")
      return unwrap(response, "Could not load RAG settings")
    },
  })
}

export function useUpdateRagSettings() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (changes: UpdateRagSettings): Promise<RagSettings> => {
      const response = await api.PATCH("/api/v1/admin/rag-settings", { body: changes })
      return unwrap(response, "Could not update RAG settings")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "rag-settings"] })
    },
  })
}
