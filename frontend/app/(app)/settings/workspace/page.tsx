"use client"

import { useState } from "react"
import { useRouter } from "next/navigation"
import { ChevronDown } from "lucide-react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { useRoles } from "@/features/admin/api"
import { useAuthStore } from "@/features/auth/store"
import {
  type WorkspaceMember,
  useAddMember,
  useRemoveMember,
  useRenameWorkspace,
  useUpdateMemberRole,
  useWorkspaceMembers,
  useWorkspaces,
  useDeleteWorkspace,
} from "@/features/workspaces/api"
import { useWorkspaceStore } from "@/features/workspaces/store"

export default function WorkspaceSettingsPage() {
  const router = useRouter()
  const currentUser = useAuthStore((state) => state.user)
  const activeWorkspaceId = useWorkspaceStore((state) => state.activeWorkspaceId)
  const { data: workspaces, isLoading: workspacesLoading } = useWorkspaces()
  const { data: members, isLoading: membersLoading, error: membersError } =
    useWorkspaceMembers(activeWorkspaceId)

  const { data: allRoles, isLoading: rolesLoading } = useRoles()
  const workspaceRoles = allRoles?.filter((role) => role.scope === "workspace") ?? []

  const renameWorkspace = useRenameWorkspace()
  const deleteWorkspace = useDeleteWorkspace()
  const updateMemberRole = useUpdateMemberRole(activeWorkspaceId ?? "")
  const removeMember = useRemoveMember(activeWorkspaceId ?? "")
  const addMember = useAddMember(activeWorkspaceId ?? "")

  const [name, setName] = useState("")
  const [inviteEmail, setInviteEmail] = useState("")

  const workspace = workspaces?.find((w) => w.id === activeWorkspaceId)
  const myMembership = members?.find((m) => m.user_id === currentUser?.id)
  const myPermissions = myMembership?.permissions ?? []
  const myWorkspaceRank = myMembership?.workspace_rank ?? null
  const canManageWorkspace = myPermissions.includes("workspace.manage")
  const canManageMembers = myPermissions.includes("workspace.members.manage")

  if (!activeWorkspaceId || workspacesLoading) {
    return (
      <div className="mx-auto w-full max-w-2xl px-6 py-8">
        <Skeleton className="h-8 w-48" />
      </div>
    )
  }

  function handleRename(event: React.FormEvent) {
    event.preventDefault()
    const trimmed = name.trim()
    if (!trimmed || !activeWorkspaceId) return

    renameWorkspace.mutate(
      { workspaceId: activeWorkspaceId, name: trimmed },
      {
        onSuccess: () => setName(""),
        onError: (error) => {
          toast.error(error instanceof Error ? error.message : "Could not rename workspace")
        },
      },
    )
  }

  async function handleDeleteWorkspace() {
    if (!activeWorkspaceId) return
    try {
      await deleteWorkspace.mutateAsync(activeWorkspaceId)
      router.push("/chat")
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not delete workspace")
      throw err
    }
  }

  function handleInvite(event: React.FormEvent) {
    event.preventDefault()
    const trimmed = inviteEmail.trim()
    if (!trimmed) return

    addMember.mutate(trimmed, {
      onSuccess: () => setInviteEmail(""),
      onError: (error) => {
        toast.error(error instanceof Error ? error.message : "Could not add member")
      },
    })
  }

  function toggleRole(userId: string, roleName: string, currentlyGranted: boolean) {
    updateMemberRole.mutate(
      { userId, role: roleName, grant: !currentlyGranted },
      { onError: (err) => toast.error(err instanceof Error ? err.message : "Update failed") },
    )
  }

  function handleRemoveMember(userId: string) {
    removeMember.mutate(userId, {
      onError: (err) => toast.error(err instanceof Error ? err.message : "Could not remove member"),
    })
  }

  return (
    <div className="mx-auto w-full max-w-2xl px-6 py-8">
      <h1 className="mb-1 text-lg font-semibold tracking-tight text-foreground">
        Workspace settings
      </h1>
      <p className="mb-6 text-sm text-muted-foreground">
        Manage {workspace?.name ?? "this workspace"}. Renaming and deleting require the
        workspace.manage permission (workspace owners).
      </p>

      {canManageWorkspace ? (
        <section className="mb-8 rounded-xl border border-border bg-card p-6">
          <h2 className="mb-4 text-sm font-semibold text-foreground">Rename</h2>
          <form onSubmit={handleRename} className="flex gap-2">
            <Input
              placeholder={workspace?.name ?? "Workspace name"}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
            <Button type="submit" disabled={!name.trim() || renameWorkspace.isPending}>
              {renameWorkspace.isPending ? "Saving..." : "Save"}
            </Button>
          </form>
        </section>
      ) : null}

      <section className="mb-8 rounded-xl border border-border bg-card p-6">
        <h2 className="mb-4 text-sm font-semibold text-foreground">Members</h2>

        {canManageMembers ? (
          <form onSubmit={handleInvite} className="mb-4 flex gap-2">
            <Input
              type="email"
              placeholder="teammate@example.com"
              value={inviteEmail}
              onChange={(event) => setInviteEmail(event.target.value)}
            />
            <Button type="submit" disabled={!inviteEmail.trim() || addMember.isPending}>
              {addMember.isPending ? "Adding..." : "Add"}
            </Button>
          </form>
        ) : null}

        {membersLoading ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : membersError ? (
          <p className="text-sm text-destructive">
            {membersError instanceof Error ? membersError.message : "Could not load members."}
          </p>
        ) : (
          <ul className="flex flex-col gap-1">
            {members?.map((member) => (
              <MemberRow
                key={member.user_id}
                member={member}
                isSelf={member.user_id === currentUser?.id}
                workspaceRoles={workspaceRoles}
                myWorkspaceRank={myWorkspaceRank}
                canManageMembers={canManageMembers}
                rolesLoading={rolesLoading}
                onToggleRole={toggleRole}
                onRemove={handleRemoveMember}
                roleMutationPending={updateMemberRole.isPending}
                removeMutationPending={removeMember.isPending}
              />
            ))}
          </ul>
        )}
      </section>

      {canManageWorkspace ? (
        <section className="rounded-xl border border-destructive/30 bg-card p-6">
          <h2 className="mb-1 text-sm font-semibold text-destructive">Danger zone</h2>
          <p className="mb-4 text-sm text-muted-foreground">
            Deleting a workspace permanently removes all of its conversations and documents. This
            can&apos;t be undone.
          </p>
          <ConfirmDialog
            trigger={<Button variant="destructive">Delete workspace</Button>}
            title="Delete workspace?"
            description={`"${workspace?.name ?? "This workspace"}" and everything in it — all conversations and documents — will be permanently deleted.`}
            onConfirm={handleDeleteWorkspace}
          />
        </section>
      ) : null}
    </div>
  )
}

function MemberRow({
  member,
  isSelf,
  workspaceRoles,
  myWorkspaceRank,
  canManageMembers,
  rolesLoading,
  onToggleRole,
  onRemove,
  roleMutationPending,
  removeMutationPending,
}: {
  readonly member: WorkspaceMember
  readonly isSelf: boolean
  readonly workspaceRoles: { name: string; rank: number }[]
  readonly myWorkspaceRank: number | null
  readonly canManageMembers: boolean
  readonly rolesLoading: boolean
  readonly onToggleRole: (userId: string, roleName: string, currentlyGranted: boolean) => void
  readonly onRemove: (userId: string) => void
  readonly roleMutationPending: boolean
  readonly removeMutationPending: boolean
}) {
  const rankByName = new Map(workspaceRoles.map((r) => [r.name, r.rank]))
  const mostSeniorRank = Math.min(
    ...member.roles.map((name) => rankByName.get(name) ?? Number.POSITIVE_INFINITY),
    Number.POSITIVE_INFINITY,
  )

  return (
    <li className="flex items-center justify-between rounded-lg px-2 py-2 text-sm">
      <div className="flex min-w-0 items-center gap-2">
        <span className="truncate text-foreground">{member.email}</span>
        {member.roles.map((role) => (
          <Badge key={role} variant={rankByName.get(role) === mostSeniorRank ? "info" : "secondary"}>
            {role}
          </Badge>
        ))}
      </div>
      {canManageMembers ? (
        <div className="flex shrink-0 gap-2">
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button variant="outline" size="sm" disabled={isSelf || rolesLoading} className="gap-1">
                Roles
                <ChevronDown className="size-3.5" aria-hidden="true" />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-64">
              <DropdownMenuLabel>
                Workspace roles {myWorkspaceRank !== null ? <span className="text-muted-foreground/70">(your rank: {myWorkspaceRank})</span> : null}
              </DropdownMenuLabel>
              {workspaceRoles.length === 0 ? (
                <p className="px-2 py-1.5 text-xs text-muted-foreground">No workspace roles defined.</p>
              ) : (
                workspaceRoles.map((role) => {
                  const granted = member.roles.includes(role.name)
                  const tooSenior = myWorkspaceRank === null || role.rank <= myWorkspaceRank
                  return (
                    <DropdownMenuCheckboxItem
                      key={role.name}
                      checked={granted}
                      disabled={roleMutationPending || tooSenior}
                      title={tooSenior ? "You can't manage a role at or above your own rank" : undefined}
                      onSelect={(event) => event.preventDefault()}
                      onCheckedChange={() => onToggleRole(member.user_id, role.name, granted)}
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
            disabled={removeMutationPending || isSelf}
            onClick={() => onRemove(member.user_id)}
            className="rounded-md border border-border px-2.5 py-1 text-xs font-medium text-destructive transition-colors hover:bg-destructive/10 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Remove
          </button>
        </div>
      ) : null}
    </li>
  )
}
