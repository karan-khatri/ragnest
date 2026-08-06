"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import {
  type Role,
  useCreateRole,
  useDeleteRole,
  usePermissions,
  useRoles,
  useUpdateRole,
  useUpdateRolePermission,
} from "@/features/admin/api"
import { useAuthStore } from "@/features/auth/store"

const SCOPES = ["platform", "workspace"] as const

export default function RolesPage() {
  const currentUser = useAuthStore((state) => state.user)
  const { data: permissions, isLoading: permissionsLoading } = usePermissions()
  const { data: roles, isLoading: rolesLoading, error } = useRoles()
  const updateRolePermission = useUpdateRolePermission()
  const updateRole = useUpdateRole()
  const deleteRole = useDeleteRole()
  const myRank = currentUser?.platform_rank ?? null

  if (currentUser && !currentUser.permissions.includes("platform.roles.manage")) {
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

  function handleRerank(roleId: string, rank: number) {
    updateRole.mutate(
      { roleId, rank },
      { onError: (err) => toast.error(err instanceof Error ? err.message : "Could not change rank") },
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
      <p className="mb-2 text-sm text-muted-foreground">
        Create custom roles and control exactly which permissions they grant. Only visible to
        users with the platform.roles.manage permission.
      </p>
      <p className="mb-6 text-sm text-muted-foreground">
        Rank controls hierarchy: lower is more senior, 0 is the highest possible authority. You
        can only create, rename, re-rank, edit the permissions of, or delete a role whose rank is
        strictly greater (more junior) than yours{myRank !== null ? ` (your rank: ${myRank})` : ""}
        . A role at rank 0 becomes permanently frozen once assigned - nobody, including its own
        holders, can ever change it again through this page.
      </p>

      <CreateRoleForm permissions={permissions ?? []} myRank={myRank} />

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
          {roles
            ?.slice()
            .sort((a, b) => a.rank - b.rank)
            .map((role) => (
              <RoleCard
                key={role.id}
                role={role}
                permissions={permissions ?? []}
                myRank={myRank}
                onTogglePermission={togglePermission}
                onRerank={handleRerank}
                onDelete={handleDeleteRole}
                permissionMutationPending={updateRolePermission.isPending}
                rerankMutationPending={updateRole.isPending}
              />
            ))}
        </div>
      )}
    </div>
  )
}

function RoleCard({
  role,
  permissions,
  myRank,
  onTogglePermission,
  onRerank,
  onDelete,
  permissionMutationPending,
  rerankMutationPending,
}: {
  readonly role: Role
  readonly permissions: { key: string; description: string }[]
  readonly myRank: number | null
  readonly onTogglePermission: (roleId: string, permissionKey: string, currentlyGranted: boolean) => void
  readonly onRerank: (roleId: string, rank: number) => void
  readonly onDelete: (roleId: string) => Promise<void>
  readonly permissionMutationPending: boolean
  readonly rerankMutationPending: boolean
}) {
  const [rankInput, setRankInput] = useState(String(role.rank))
  const tooSenior = myRank === null || role.rank <= myRank
  const relevantPermissions = permissions.filter((p) => p.key.startsWith(`${role.scope}.`))

  return (
    <div className="rounded-xl border border-border bg-card p-5">
      <div className="mb-3 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <span className="font-medium text-foreground">{role.name}</span>
          <Badge variant="outline">{role.scope}</Badge>
          <Badge variant="secondary">rank {role.rank}</Badge>
          {role.is_system ? <Badge variant="secondary">built-in</Badge> : null}
        </div>
        <ConfirmDialog
          trigger={
            <Button variant="destructive" size="sm" disabled={tooSenior}>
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
          onConfirm={() => onDelete(role.id)}
        />
      </div>

      <div className="mb-3 flex items-center gap-2">
        <span className="text-xs text-muted-foreground">Rank</span>
        <Input
          type="number"
          value={rankInput}
          disabled={tooSenior}
          onChange={(event) => setRankInput(event.target.value)}
          className="h-7 w-20 text-xs"
        />
        <Button
          variant="outline"
          size="xs"
          disabled={tooSenior || rerankMutationPending || Number(rankInput) === role.rank || rankInput.trim() === ""}
          onClick={() => onRerank(role.id, Number(rankInput))}
        >
          Save rank
        </Button>
        {tooSenior ? (
          <span className="text-xs text-muted-foreground/70">
            (you can&apos;t manage a role at or above your own rank)
          </span>
        ) : null}
      </div>

      <div className="flex flex-wrap gap-2">
        {relevantPermissions.map((permission) => {
          const granted = role.permissions.includes(permission.key)
          return (
            <button
              key={permission.key}
              type="button"
              title={permission.description}
              disabled={permissionMutationPending || tooSenior}
              onClick={() => onTogglePermission(role.id, permission.key, granted)}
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
  )
}

function CreateRoleForm({
  permissions,
  myRank,
}: {
  readonly permissions: { key: string; description: string }[]
  readonly myRank: number | null
}) {
  const [name, setName] = useState("")
  const [scope, setScope] = useState<(typeof SCOPES)[number]>("workspace")
  const [rank, setRank] = useState(String((myRank ?? 0) + 10))
  const [selectedPermissions, setSelectedPermissions] = useState<Set<string>>(new Set())
  const createRole = useCreateRole()

  const relevantPermissions = permissions.filter((p) => p.key.startsWith(`${scope}.`))
  const rankValue = Number(rank)
  const rankIsValid = rank.trim() !== "" && Number.isInteger(rankValue) && (myRank === null || rankValue > myRank)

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
    if (!trimmed || !rankIsValid) return

    createRole.mutate(
      { name: trimmed, scope, rank: rankValue, permissions: Array.from(selectedPermissions) },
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
          onChange={(event) => {
            setScope(event.target.value as (typeof SCOPES)[number])
            setSelectedPermissions(new Set())
          }}
          className="h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
        >
          {SCOPES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        <Input
          type="number"
          title="Rank - lower is more senior, must be greater than your own rank"
          value={rank}
          onChange={(event) => setRank(event.target.value)}
          className="w-24"
        />
      </div>
      {!rankIsValid ? (
        <p className="mb-3 text-xs text-destructive">
          Rank must be a whole number greater than your own rank{myRank !== null ? ` (${myRank})` : ""}.
        </p>
      ) : null}
      <div className="mb-3 flex flex-wrap gap-2">
        {relevantPermissions.map((permission) => {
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
      <Button type="submit" disabled={!name.trim() || !rankIsValid || createRole.isPending}>
        {createRole.isPending ? "Creating..." : "Create role"}
      </Button>
    </form>
  )
}
