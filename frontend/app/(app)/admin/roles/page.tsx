"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import {
  useCreateRole,
  useDeleteRole,
  usePermissions,
  useRoles,
  useUpdateRolePermission,
} from "@/features/admin/api"
import { useAuthStore } from "@/features/auth/store"

const SCOPES = ["platform", "workspace"] as const

export default function RolesPage() {
  const currentUser = useAuthStore((state) => state.user)
  const { data: permissions, isLoading: permissionsLoading } = usePermissions()
  const { data: roles, isLoading: rolesLoading, error } = useRoles()
  const updateRolePermission = useUpdateRolePermission()
  const deleteRole = useDeleteRole()

  if (currentUser && !currentUser.roles.includes("platform_admin")) {
    return (
      <div className="mx-auto w-full max-w-3xl px-6 py-8">
        <p className="text-sm text-muted-foreground">
          You don&apos;t have access to this page.
        </p>
      </div>
    )
  }

  function togglePermission(roleId: string, permissionKey: string, currentlyGranted: boolean) {
    updateRolePermission.mutate(
      { roleId, permission: permissionKey, grant: !currentlyGranted },
      { onError: (err) => toast.error(err instanceof Error ? err.message : "Update failed") },
    )
  }

  async function handleDeleteRole(roleId: string) {
    try {
      await deleteRole.mutateAsync(roleId)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not delete role")
      throw err
    }
  }

  return (
    <div className="mx-auto w-full max-w-4xl px-6 py-8">
      <h1 className="mb-1 text-lg font-semibold tracking-tight text-foreground">Roles & permissions</h1>
      <p className="mb-6 text-sm text-muted-foreground">
        Create custom roles and control exactly which permissions they grant. Only visible to
        users with the platform.roles.manage permission.
      </p>

      <CreateRoleForm permissions={permissions ?? []} />

      {rolesLoading || permissionsLoading ? (
        <div className="mt-6 flex flex-col gap-3">
          <Skeleton className="h-32 w-full" />
          <Skeleton className="h-32 w-full" />
        </div>
      ) : error ? (
        <p className="mt-6 text-sm text-destructive">
          {error instanceof Error ? error.message : "Could not load roles."}
        </p>
      ) : (
        <div className="mt-6 flex flex-col gap-4">
          {roles?.map((role) => (
            <div key={role.id} className="rounded-xl border border-border bg-card p-5">
              <div className="mb-3 flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="font-medium text-foreground">{role.name}</span>
                  <Badge variant="outline">{role.scope}</Badge>
                  {role.is_system ? <Badge variant="secondary">built-in</Badge> : null}
                </div>
                <ConfirmDialog
                  trigger={
                    <Button variant="destructive" size="sm">
                      Delete
                    </Button>
                  }
                  title={`Delete role "${role.name}"?`}
                  description={
                    role.is_system
                      ? `"${role.name}" is a built-in role the app relies on by name. Deleting it will immediately strip it from everyone who has it, and creating new workspaces or adding members may break until the app is restarted. This can't be undone.`
                      : "Anyone currently granted this role will immediately lose the permissions it carries. This can't be undone."
                  }
                  confirmLabel={role.is_system ? "Delete anyway" : "Delete"}
                  onConfirm={() => handleDeleteRole(role.id)}
                />
              </div>
              <div className="flex flex-wrap gap-2">
                {permissions?.map((permission) => {
                  const granted = role.permissions.includes(permission.key)
                  return (
                    <button
                      key={permission.key}
                      type="button"
                      title={permission.description}
                      disabled={updateRolePermission.isPending}
                      onClick={() => togglePermission(role.id, permission.key, granted)}
                      className={
                        granted
                          ? "rounded-full border border-primary/40 bg-primary/10 px-2.5 py-1 text-xs font-medium text-primary transition-colors disabled:cursor-not-allowed disabled:opacity-60"
                          : "rounded-full border border-border px-2.5 py-1 text-xs font-medium text-muted-foreground transition-colors hover:bg-secondary disabled:cursor-not-allowed disabled:opacity-60"
                      }
                    >
                      {permission.key}
                    </button>
                  )
                })}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function CreateRoleForm({ permissions }: { readonly permissions: { key: string; description: string }[] }) {
  const [name, setName] = useState("")
  const [scope, setScope] = useState<(typeof SCOPES)[number]>("workspace")
  const [selectedPermissions, setSelectedPermissions] = useState<Set<string>>(new Set())
  const createRole = useCreateRole()

  function togglePermission(key: string) {
    setSelectedPermissions((prev) => {
      const next = new Set(prev)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  }

  function handleSubmit(event: React.FormEvent) {
    event.preventDefault()
    const trimmed = name.trim()
    if (!trimmed) return

    createRole.mutate(
      { name: trimmed, scope, permissions: Array.from(selectedPermissions) },
      {
        onSuccess: () => {
          setName("")
          setSelectedPermissions(new Set())
        },
        onError: (error) => {
          toast.error(error instanceof Error ? error.message : "Could not create role")
        },
      },
    )
  }

  return (
    <form onSubmit={handleSubmit} className="rounded-xl border border-border bg-card p-5">
      <h2 className="mb-3 text-sm font-semibold text-foreground">Create a role</h2>
      <div className="mb-3 flex gap-2">
        <Input
          placeholder="Role name"
          value={name}
          onChange={(event) => setName(event.target.value)}
        />
        <select
          value={scope}
          onChange={(event) => setScope(event.target.value as (typeof SCOPES)[number])}
          className="h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {SCOPES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
      </div>
      <div className="mb-3 flex flex-wrap gap-2">
        {permissions.map((permission) => {
          const checked = selectedPermissions.has(permission.key)
          return (
            <button
              key={permission.key}
              type="button"
              title={permission.description}
              onClick={() => togglePermission(permission.key)}
              className={
                checked
                  ? "rounded-full border border-primary/40 bg-primary/10 px-2.5 py-1 text-xs font-medium text-primary transition-colors"
                  : "rounded-full border border-border px-2.5 py-1 text-xs font-medium text-muted-foreground transition-colors hover:bg-secondary"
              }
            >
              {permission.key}
            </button>
          )
        })}
      </div>
      <Button type="submit" disabled={!name.trim() || createRole.isPending}>
        {createRole.isPending ? "Creating..." : "Create role"}
      </Button>
    </form>
  )
}
