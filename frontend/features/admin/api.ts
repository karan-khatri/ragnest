"use client"

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { api, extractErrorMessage } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type AdminUser = components["schemas"]["AdminUserResponse"]
export type AdminWorkspace = components["schemas"]["AdminWorkspaceResponse"]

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
      role,
      isActive,
    }: {
      userId: string
      role?: string
      isActive?: boolean
    }): Promise<AdminUser> => {
      const response = await api.PATCH("/api/v1/admin/users/{user_id}", {
        params: { path: { user_id: userId } },
        body: { role, is_active: isActive },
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
