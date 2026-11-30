"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, extractErrorMessage, unwrap, unwrapVoid } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type AdminUser = components["schemas"]["AdminUserResponse"]
export type AdminWorkspace = components["schemas"]["AdminWorkspaceResponse"]
export type RagSettings = components["schemas"]["RagSettingsResponse"]
export type UpdateRagSettings = components["schemas"]["UpdateRagSettingsRequest"]
export type ModelProvider = components["schemas"]["ModelProviderResponse"]
export type PromptTemplate = components["schemas"]["PromptTemplateResponse"]
export type RebuildIndexStatus = components["schemas"]["RebuildIndexStatusResponse"]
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

/** `null` means no pipeline has been configured yet - a fresh install, not an
 * error, which is why this doesn't go through unwrap(). */
export function useRagSettings() {
  return useQuery({
    queryKey: ["admin", "rag-settings"],
    queryFn: async (): Promise<RagSettings | null> => {
      const { data, error } = await api.GET("/api/v1/admin/rag-settings")
      if (error || !data) {
        throw new Error(extractErrorMessage(error, "Could not load RAG settings"))
      }
      return data.data ?? null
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

export function useModelProviders(kind?: string, options?: { activeOnly?: boolean }) {
  const activeOnly = options?.activeOnly ?? true
  return useQuery({
    queryKey: ["admin", "model-providers", kind ?? "all", activeOnly],
    queryFn: async (): Promise<ModelProvider[]> => {
      const response = await api.GET("/api/v1/admin/model-providers", {
        params: { query: { kind, active_only: activeOnly } },
      })
      return unwrap(response, "Could not load model providers")
    },
  })
}

export type CreateModelProvider = components["schemas"]["CreateModelProviderRequest"]
export type UpdateModelProvider = components["schemas"]["UpdateModelProviderRequest"]

// A provider mutation also invalidates the chat feature's ["llm-models"]
// query (features/chat/api.ts's useLlmModels) - they read the same backend
// registry but live in different query-key namespaces, so this is the only
// way an already-open chat tab picks up a newly-added/deactivated model
// without a full reload (the query client disables refetchOnWindowFocus
// globally - see lib/query-client.ts).
function invalidateModelProviderQueries(queryClient: ReturnType<typeof useQueryClient>) {
  void queryClient.invalidateQueries({ queryKey: ["admin", "model-providers"] })
  void queryClient.invalidateQueries({ queryKey: ["llm-models"] })
}

export function useCreateModelProvider() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (payload: CreateModelProvider): Promise<ModelProvider> => {
      const response = await api.POST("/api/v1/admin/model-providers", { body: payload })
      return unwrap(response, "Could not create model provider")
    },
    onSuccess: () => invalidateModelProviderQueries(queryClient),
  })
}

export function useUpdateModelProvider() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async ({
      providerId,
      changes,
    }: {
      providerId: string
      changes: UpdateModelProvider
    }): Promise<ModelProvider> => {
      const response = await api.PATCH("/api/v1/admin/model-providers/{provider_id}", {
        params: { path: { provider_id: providerId } },
        body: changes,
      })
      return unwrap(response, "Could not update model provider")
    },
    onSuccess: () => invalidateModelProviderQueries(queryClient),
  })
}

export function useDeleteModelProvider() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (providerId: string): Promise<void> => {
      const response = await api.DELETE("/api/v1/admin/model-providers/{provider_id}", {
        params: { path: { provider_id: providerId } },
      })
      unwrapVoid(response, "Could not delete model provider")
    },
    onSuccess: () => invalidateModelProviderQueries(queryClient),
  })
}

export function usePromptTemplates(role?: string) {
  return useQuery({
    queryKey: ["admin", "prompt-templates", role ?? "all"],
    queryFn: async (): Promise<PromptTemplate[]> => {
      const response = await api.GET("/api/v1/admin/prompt-templates", {
        params: { query: { role } },
      })
      return unwrap(response, "Could not load prompt templates")
    },
  })
}

export function useCreatePromptTemplate() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (payload: {
      role: string
      name: string
      content: string
    }): Promise<PromptTemplate> => {
      const response = await api.POST("/api/v1/admin/prompt-templates", { body: payload })
      return unwrap(response, "Could not create prompt template")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "prompt-templates"] })
    },
  })
}

export function useRebuildIndexStatus() {
  return useQuery({
    queryKey: ["admin", "rebuild-index-status"],
    queryFn: async (): Promise<RebuildIndexStatus> => {
      const response = await api.GET("/api/v1/admin/rag-settings/rebuild-index")
      return unwrap(response, "Could not load rebuild status")
    },
    // Poll every 2s while a rebuild is running, so progress updates without
    // the admin needing to refresh; stop once it's idle/completed.
    refetchInterval: (query) => (query.state.data?.status === "running" ? 2000 : false),
  })
}

export function useStartRebuildIndex() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (): Promise<RebuildIndexStatus> => {
      const response = await api.POST("/api/v1/admin/rag-settings/rebuild-index")
      return unwrap(response, "Could not start index rebuild")
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["admin", "rebuild-index-status"] })
    },
  })
}
