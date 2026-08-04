"use client"

import type React from "react"
import { useEffect, useState } from "react"
import { Check, ChevronsUpDown, Plus } from "lucide-react"
import { toast } from "sonner"

import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { useCreateWorkspace, useWorkspaces } from "./api"
import { useWorkspaceStore } from "./store"

export function WorkspaceSwitcher() {
  const { data: workspaces, isLoading } = useWorkspaces()
  const activeWorkspaceId = useWorkspaceStore((state) => state.activeWorkspaceId)
  const setActiveWorkspaceId = useWorkspaceStore((state) => state.setActiveWorkspaceId)
  const [createOpen, setCreateOpen] = useState(false)

  // Default to the first workspace once loaded, or if the stored id no longer
  // belongs to this account (e.g. a stale value from a previous session).
  useEffect(() => {
    if (!workspaces || workspaces.length === 0) return
    const stillValid = workspaces.some((workspace) => workspace.id === activeWorkspaceId)
    if (!stillValid) {
      setActiveWorkspaceId(workspaces[0].id)
    }
  }, [workspaces, activeWorkspaceId, setActiveWorkspaceId])

  if (isLoading) {
    return <Skeleton className="mx-3 mt-2 h-9 w-[calc(100%-1.5rem)]" />
  }

  const activeWorkspace = workspaces?.find((workspace) => workspace.id === activeWorkspaceId)

  return (
    <>
      <div className="px-3 pt-2">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              className="flex h-9 w-full items-center justify-between rounded-lg border border-border px-3 text-sm font-medium text-sidebar-foreground transition-colors hover:bg-sidebar-accent/60"
            >
              <span className="min-w-0 truncate">
                {activeWorkspace?.name ?? "Select workspace"}
              </span>
              <ChevronsUpDown className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-56">
            {workspaces?.map((workspace) => (
              <DropdownMenuItem
                key={workspace.id}
                onClick={() => setActiveWorkspaceId(workspace.id)}
              >
                {workspace.id === activeWorkspaceId ? (
                  <Check className="size-4" />
                ) : (
                  <span className="size-4" />
                )}
                <span className="min-w-0 flex-1 truncate">{workspace.name}</span>
              </DropdownMenuItem>
            ))}
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={() => setCreateOpen(true)}>
              <Plus />
              New workspace
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <CreateWorkspaceDialog open={createOpen} onOpenChange={setCreateOpen} />
    </>
  )
}

function CreateWorkspaceDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const [name, setName] = useState("")
  const createWorkspace = useCreateWorkspace()
  const setActiveWorkspaceId = useWorkspaceStore((state) => state.setActiveWorkspaceId)

  function handleSubmit(event: React.FormEvent) {
    event.preventDefault()
    const trimmed = name.trim()
    if (!trimmed) return

    createWorkspace.mutate(trimmed, {
      onSuccess: (workspace) => {
        setActiveWorkspaceId(workspace.id)
        setName("")
        onOpenChange(false)
      },
      onError: (error) => {
        toast.error(error instanceof Error ? error.message : "Could not create workspace")
      },
    })
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>New workspace</DialogTitle>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          <Input
            autoFocus
            placeholder="Workspace name"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <button
            type="submit"
            disabled={!name.trim() || createWorkspace.isPending}
            className="flex h-9 w-full items-center justify-center rounded-lg bg-primary text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-60"
          >
            {createWorkspace.isPending ? "Creating..." : "Create workspace"}
          </button>
        </form>
      </DialogContent>
    </Dialog>
  )
}
