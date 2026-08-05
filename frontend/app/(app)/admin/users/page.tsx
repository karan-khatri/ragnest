"use client"

import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Skeleton } from "@/components/ui/skeleton"
import { useAdminUsers, useUpdateUser, useUpdateUserRole } from "@/features/admin/api"
import { useAuthStore } from "@/features/auth/store"

export default function AdminUsersPage() {
  const currentUser = useAuthStore((state) => state.user)
  const { data: users, isLoading, error } = useAdminUsers()
  const updateUser = useUpdateUser()
  const updateUserRole = useUpdateUserRole()

  if (currentUser && !currentUser.roles.includes("platform_admin")) {
    return (
      <div className="mx-auto w-full max-w-2xl px-6 py-8">
        <p className="text-sm text-muted-foreground">
          You don&apos;t have access to this page.
        </p>
      </div>
    )
  }

  function toggleRole(userId: string, isCurrentlyAdmin: boolean) {
    updateUserRole.mutate(
      { userId, role: "platform_admin", grant: !isCurrentlyAdmin },
      { onError: (err) => toast.error(err instanceof Error ? err.message : "Update failed") },
    )
  }

  function toggleActive(userId: string, currentlyActive: boolean) {
    updateUser.mutate(
      { userId, isActive: !currentlyActive },
      { onError: (err) => toast.error(err instanceof Error ? err.message : "Update failed") },
    )
  }

  return (
    <div className="mx-auto w-full max-w-4xl px-6 py-8">
      <h1 className="mb-1 text-lg font-semibold tracking-tight text-foreground">Users</h1>
      <p className="mb-6 text-sm text-muted-foreground">
        Platform-wide user management. Only visible to users with the platform.users.manage
        permission.
      </p>

      {isLoading ? (
        <div className="flex flex-col gap-2">
          <Skeleton className="h-12 w-full" />
          <Skeleton className="h-12 w-full" />
          <Skeleton className="h-12 w-full" />
        </div>
      ) : error ? (
        <p className="text-sm text-destructive">
          {error instanceof Error ? error.message : "Could not load users."}
        </p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-border bg-card text-left text-xs text-muted-foreground uppercase">
                <th className="px-4 py-2 font-medium">Email</th>
                <th className="px-4 py-2 font-medium">Roles</th>
                <th className="px-4 py-2 font-medium">Status</th>
                <th className="px-4 py-2 font-medium">Joined</th>
                <th className="px-4 py-2 font-medium" />
              </tr>
            </thead>
            <tbody>
              {users?.map((user) => {
                const isAdmin = user.roles.includes("platform_admin")
                return (
                  <tr key={user.id} className="border-b border-border/60 last:border-0">
                    <td className="px-4 py-3 text-foreground">{user.email}</td>
                    <td className="px-4 py-3">
                      {user.roles.length > 0 ? (
                        <div className="flex flex-wrap gap-1">
                          {user.roles.map((role) => (
                            <Badge key={role} variant={role === "platform_admin" ? "info" : "secondary"}>
                              {role}
                            </Badge>
                          ))}
                        </div>
                      ) : (
                        <Badge variant="secondary">user</Badge>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <Badge variant={user.is_active ? "success" : "destructive"}>
                        {user.is_active ? "Active" : "Deactivated"}
                      </Badge>
                    </td>
                    <td className="px-4 py-3 text-muted-foreground">
                      {new Date(user.created_at).toLocaleDateString()}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-2">
                        <button
                          type="button"
                          disabled={updateUserRole.isPending || user.id === currentUser?.id}
                          onClick={() => toggleRole(user.id, isAdmin)}
                          className="rounded-md border border-border px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {isAdmin ? "Demote" : "Promote"}
                        </button>
                        <button
                          type="button"
                          disabled={updateUser.isPending || user.id === currentUser?.id}
                          onClick={() => toggleActive(user.id, user.is_active)}
                          className="rounded-md border border-border px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {user.is_active ? "Deactivate" : "Activate"}
                        </button>
                      </div>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
