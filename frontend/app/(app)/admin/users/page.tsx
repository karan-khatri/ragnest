"use client"

import { toast } from "sonner"

import { AccessDenied } from "@/components/ui/access-denied"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { QueryError } from "@/components/ui/query-error"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { type AdminUser, useAdminUsers, useRoles, useUpdateUser, useUpdateUserRole } from "@/features/admin/api"
import { RoleAssignmentMenu } from "@/features/admin/role-assignment-menu"
import { useAuthStore } from "@/features/auth/store"
import { getMostSeniorRank, outranks } from "@/lib/utils"

export default function AdminUsersPage() {
  const currentUser = useAuthStore((state) => state.user)
  const { data: users, isLoading, error } = useAdminUsers()
  const { data: allRoles, isLoading: rolesLoading } = useRoles()
  const updateUser = useUpdateUser()
  const updateUserRole = useUpdateUserRole()

  if (currentUser && !currentUser.permissions.includes("platform.users.manage")) {
    return <AccessDenied />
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
        <QueryError error={error} fallback="Could not load users." />
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Email</TableHead>
              <TableHead>Roles</TableHead>
              <TableHead>Status</TableHead>
              <TableHead>Joined</TableHead>
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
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
          </TableBody>
        </Table>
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
  const mostSeniorRank = getMostSeniorRank(user.roles, rankByName)
  const canChangeStatus = outranks(myRank, user.platform_rank)

  return (
    <TableRow>
      <TableCell className="text-foreground">{user.email}</TableCell>
      <TableCell>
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
      </TableCell>
      <TableCell>
        <Badge variant={user.is_active ? "success" : "destructive"}>
          {user.is_active ? "Active" : "Deactivated"}
        </Badge>
      </TableCell>
      <TableCell className="text-muted-foreground">
        {new Date(user.created_at).toLocaleDateString()}
      </TableCell>
      <TableCell>
        <div className="flex justify-end gap-2">
          <RoleAssignmentMenu
            scopeLabel="Platform roles"
            roles={platformRoles}
            grantedRoleNames={user.roles}
            myRank={myRank}
            disabled={isSelf || rolesLoading}
            pending={roleMutationPending}
            onToggle={(roleName, granted) => onToggleRole(user.id, roleName, granted)}
            emptyMessage="No platform roles defined."
          />
          <Button
            variant="outline"
            size="sm"
            disabled={activeMutationPending || isSelf || !canChangeStatus}
            title={
              !isSelf && !canChangeStatus ? "You can't manage a user at or above your own rank" : undefined
            }
            onClick={() => onToggleActive(user.id, user.is_active)}
          >
            {user.is_active ? "Deactivate" : "Activate"}
          </Button>
        </div>
      </TableCell>
    </TableRow>
  )
}
