"use client"

import { ChevronDown } from "lucide-react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Skeleton } from "@/components/ui/skeleton"
import { type AdminUser, useAdminUsers, useRoles, useUpdateUser, useUpdateUserRole } from "@/features/admin/api"
import { useAuthStore } from "@/features/auth/store"

export default function AdminUsersPage() {
  const currentUser = useAuthStore((state) => state.user)
  const { data: users, isLoading, error } = useAdminUsers()
  const { data: allRoles, isLoading: rolesLoading } = useRoles()
  const updateUser = useUpdateUser()
  const updateUserRole = useUpdateUserRole()

  if (currentUser && !currentUser.permissions.includes("platform.users.manage")) {
    return (
      <div className="mx-auto w-full max-w-2xl px-6 py-8">
        <p className="text-sm text-muted-foreground">
          You don&apos;t have access to this page.
        </p>
      </div>
    )
  }

  const platformRoles = allRoles?.filter((role) => role.scope === "platform") ?? []
  const myRank = currentUser?.platform_rank ?? null

  function toggleRole(userId: string, roleName: string, currentlyGranted: boolean) {
    updateUserRole.mutate(
      { userId, role: roleName, grant: !currentlyGranted },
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
              {users?.map((user) => (
                <UserRow
                  key={user.id}
                  user={user}
                  isSelf={user.id === currentUser?.id}
                  platformRoles={platformRoles}
                  myRank={myRank}
                  rolesLoading={rolesLoading}
                  onToggleRole={toggleRole}
                  onToggleActive={toggleActive}
                  roleMutationPending={updateUserRole.isPending}
                  activeMutationPending={updateUser.isPending}
                />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function UserRow({
  user,
  isSelf,
  platformRoles,
  myRank,
  rolesLoading,
  onToggleRole,
  onToggleActive,
  roleMutationPending,
  activeMutationPending,
}: {
  readonly user: AdminUser
  readonly isSelf: boolean
  readonly platformRoles: { name: string; rank: number }[]
  readonly myRank: number | null
  readonly rolesLoading: boolean
  readonly onToggleRole: (userId: string, roleName: string, currentlyGranted: boolean) => void
  readonly onToggleActive: (userId: string, currentlyActive: boolean) => void
  readonly roleMutationPending: boolean
  readonly activeMutationPending: boolean
}) {
  const rankByName = new Map(platformRoles.map((r) => [r.name, r.rank]))
  // The most senior (lowest-rank) of this user's roles - highlighted, since
  // rank (not a hardcoded role name) is what determines standing now.
  const mostSeniorRank = Math.min(
    ...user.roles.map((name) => rankByName.get(name) ?? Number.POSITIVE_INFINITY),
    Number.POSITIVE_INFINITY,
  )

  return (
    <tr className="border-b border-border/60 last:border-0">
      <td className="px-4 py-3 text-foreground">{user.email}</td>
      <td className="px-4 py-3">
        {user.roles.length > 0 ? (
          <div className="flex flex-wrap gap-1">
            {user.roles.map((role) => (
              <Badge
                key={role}
                variant={rankByName.get(role) === mostSeniorRank ? "info" : "secondary"}
              >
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
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="sm" disabled={isSelf || rolesLoading} className="gap-1">
                Roles
                <ChevronDown className="size-3.5" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
              <DropdownMenuLabel>
                Platform roles {myRank !== null ? <span className="text-muted-foreground/70">(your rank: {myRank})</span> : null}
              </DropdownMenuLabel>
              {platformRoles.length === 0 ? (
                <p className="px-2 py-1.5 text-xs text-muted-foreground">No platform roles defined.</p>
              ) : (
                platformRoles.map((role) => {
                  const granted = user.roles.includes(role.name)
                  const tooSenior = myRank === null || role.rank <= myRank
                  return (
                    <DropdownMenuCheckboxItem
                      key={role.name}
                      checked={granted}
                      disabled={roleMutationPending || tooSenior}
                      title={tooSenior ? "You can't manage a role at or above your own rank" : undefined}
                      onSelect={(event) => event.preventDefault()}
                      onCheckedChange={() => onToggleRole(user.id, role.name, granted)}
                    >
                      {role.name} <span className="text-muted-foreground/70">(rank {role.rank})</span>
                    </DropdownMenuCheckboxItem>
                  )
                })
              )}
            </DropdownMenuContent>
          </DropdownMenu>
          <button
            type="button"
            disabled={activeMutationPending || isSelf}
            onClick={() => onToggleActive(user.id, user.is_active)}
            className="rounded-md border border-border px-2.5 py-1 text-xs font-medium text-foreground transition-colors hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-50"
          >
            {user.is_active ? "Deactivate" : "Activate"}
          </button>
        </div>
      </td>
    </tr>
  )
}
