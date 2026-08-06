"use client"

import { useState } from "react"
import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import {
  ChevronsUpDown,
  FileText,
  KeyRound,
  ListOrdered,
  LogOut,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  Plus,
  Settings,
  Shield,
  Trash2,
  User,
  Users,
} from "lucide-react"
import { toast } from "sonner"

import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import {
  type Conversation,
  useConversations,
  useDeleteConversation,
  useRenameConversation,
} from "@/features/chat/api"
import { logout } from "@/features/auth/api"
import { useAuthStore } from "@/features/auth/store"
import { WorkspaceSwitcher } from "@/features/workspaces/workspace-switcher"
import { useWorkspaceStore } from "@/features/workspaces/store"
import { deriveConversationTitle, formatRelativeTime } from "@/lib/utils"

const navItems = [
  { label: "Chat", href: "/chat", icon: MessageSquare },
  { label: "Documents", href: "/documents", icon: FileText },
  { label: "Workspace", href: "/settings/workspace", icon: Users },
]

export function Sidebar() {
  const pathname = usePathname()
  const router = useRouter()
  const user = useAuthStore((state) => state.user)
  const activeWorkspaceId = useWorkspaceStore((state) => state.activeWorkspaceId)
  const { data: conversations, isLoading } = useConversations()

  function handleNewConversation() {
    // Deliberately does not create a Conversation row - the empty /chat page
    // creates one lazily on the first message send (see app/(app)/chat/page.tsx).
    router.push("/chat")
  }

  function handleLogout() {
    logout()
    router.push("/login")
  }

  return (
    <aside className="flex h-svh w-[260px] shrink-0 flex-col border-r border-border bg-sidebar">
      <div className="flex h-14 items-center px-5">
        <Link href="/chat" className="flex items-center gap-2 text-sidebar-foreground">
          <span className="flex size-6 items-center justify-center rounded-md bg-primary text-primary-foreground">
            <MessageSquare className="size-3.5" aria-hidden="true" />
          </span>
          <span className="text-[15px] font-semibold tracking-tight">RagNest</span>
        </Link>
      </div>

      <WorkspaceSwitcher />

      <div className="px-3 pt-2 pb-2">
        <button
          type="button"
          onClick={handleNewConversation}
          disabled={!activeWorkspaceId}
          className="flex h-9 w-full items-center gap-2 rounded-lg bg-primary px-3 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-60"
        >
          <Plus className="size-4" aria-hidden="true" />
          New conversation
        </button>
      </div>

      <nav className="px-3 pt-2">
        <ul className="flex flex-col gap-0.5">
          {[
            ...navItems,
            // Gated on the exact permission each page enforces server-side
            // - not a hardcoded role name, which isn't stable (any role,
            // including seeded ones, can be renamed/re-ranked/deleted).
            ...(user?.permissions.includes("platform.users.manage")
              ? [{ label: "Admin", href: "/admin/users", icon: Shield }]
              : []),
            ...(user?.permissions.includes("platform.roles.manage")
              ? [{ label: "Roles", href: "/admin/roles", icon: KeyRound }]
              : []),
            ...(user?.permissions.includes("platform.rag_settings.manage")
              ? [{ label: "RAG Settings", href: "/admin/rag-settings", icon: Settings }]
              : []),
            ...(user?.permissions.includes("platform.users.manage")
              ? [{ label: "Audit Log", href: "/admin/audit-log", icon: ListOrdered }]
              : []),
          ].map((item) => {
            const Icon = item.icon
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`)
            return (
              <li key={item.label}>
                <Link
                  href={item.href}
                  aria-current={active ? "page" : undefined}
                  className={
                    active
                      ? "flex h-9 items-center gap-2.5 rounded-lg bg-sidebar-accent px-3 text-sm font-medium text-sidebar-accent-foreground"
                      : "flex h-9 items-center gap-2.5 rounded-lg px-3 text-sm font-medium text-muted-foreground transition-colors hover:bg-sidebar-accent/60 hover:text-sidebar-foreground"
                  }
                >
                  <Icon className="size-4" aria-hidden="true" />
                  {item.label}
                </Link>
              </li>
            )
          })}
        </ul>
      </nav>

      <div className="flex-1 overflow-y-auto px-3 py-4">
        <p className="px-3 pb-2 text-xs font-medium tracking-wider text-muted-foreground/70 uppercase">
          Recent
        </p>
        {isLoading ? (
          <div className="flex flex-col gap-2 px-3">
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
            <Skeleton className="h-8 w-full" />
          </div>
        ) : conversations && conversations.length > 0 ? (
          <ul className="flex flex-col gap-0.5">
            {conversations.map((conversation) => (
              <ConversationRow
                key={conversation.id}
                conversation={conversation}
                active={pathname === `/chat/${conversation.id}`}
              />
            ))}
          </ul>
        ) : (
          <p className="px-3 text-sm text-muted-foreground">
            No conversations yet — ask something to get started.
          </p>
        )}
      </div>

      <div className="border-t border-border p-3">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              className="flex w-full items-center gap-3 rounded-lg px-2 py-2 text-left transition-colors hover:bg-sidebar-accent/60"
            >
              <Avatar>
                <AvatarFallback>{(user?.email ?? "?").charAt(0).toUpperCase()}</AvatarFallback>
              </Avatar>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm text-sidebar-foreground">
                  {user?.email ?? "Loading…"}
                </span>
              </span>
              <ChevronsUpDown className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-56">
            <DropdownMenuItem asChild>
              <Link href="/settings/profile">
                <User />
                Settings
              </Link>
            </DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={handleLogout}>
              <LogOut />
              Log out
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </aside>
  )
}

function ConversationRow({
  conversation,
  active,
}: {
  readonly conversation: Conversation
  readonly active: boolean
}) {
  const router = useRouter()
  const [renameOpen, setRenameOpen] = useState(false)
  const deleteConversation = useDeleteConversation()

  async function handleDelete() {
    try {
      await deleteConversation.mutateAsync(conversation.id)
      if (active) router.push("/chat")
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not delete conversation")
      throw err
    }
  }

  return (
    <li className="group/row relative">
      <Link
        href={`/chat/${conversation.id}`}
        aria-current={active ? "true" : undefined}
        className={
          active
            ? "flex items-center gap-2 rounded-lg bg-sidebar-accent py-2 pr-8 pl-3 text-sidebar-accent-foreground"
            : "flex items-center gap-2 rounded-lg py-2 pr-8 pl-3 text-muted-foreground transition-colors hover:bg-sidebar-accent/60 hover:text-sidebar-foreground"
        }
      >
        <span className="min-w-0 flex-1 truncate text-sm">
          {deriveConversationTitle(conversation.title)}
        </span>
        <span className="shrink-0 text-xs text-muted-foreground/70 group-hover/row:hidden">
          {formatRelativeTime(conversation.updated_at)}
        </span>
      </Link>

      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            variant="ghost"
            size="icon-xs"
            className="absolute top-1/2 right-1.5 -translate-y-1/2 opacity-0 group-hover/row:opacity-100 data-[popup-open]:opacity-100"
            aria-label={`Options for ${deriveConversationTitle(conversation.title)}`}
          >
            <MoreHorizontal className="size-3.5" aria-hidden="true" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem onClick={() => setRenameOpen(true)}>
            <Pencil />
            Rename
          </DropdownMenuItem>
          <ConfirmDialog
            trigger={
              <DropdownMenuItem
                className="text-destructive [&_svg]:text-destructive"
                onSelect={(event) => event.preventDefault()}
              >
                <Trash2 />
                Delete
              </DropdownMenuItem>
            }
            title="Delete conversation?"
            description="This conversation and its messages will be permanently removed. This can't be undone."
            onConfirm={handleDelete}
          />
        </DropdownMenuContent>
      </DropdownMenu>

      <RenameConversationDialog
        conversation={conversation}
        open={renameOpen}
        onOpenChange={setRenameOpen}
      />
    </li>
  )
}

function RenameConversationDialog({
  conversation,
  open,
  onOpenChange,
}: {
  readonly conversation: Conversation
  readonly open: boolean
  readonly onOpenChange: (open: boolean) => void
}) {
  const [title, setTitle] = useState(conversation.title ?? "")
  const renameConversation = useRenameConversation()

  function handleSubmit(event: React.FormEvent) {
    event.preventDefault()
    const trimmed = title.trim()
    if (!trimmed) return

    renameConversation.mutate(
      { conversationId: conversation.id, title: trimmed },
      {
        onSuccess: () => onOpenChange(false),
        onError: (error) => {
          toast.error(error instanceof Error ? error.message : "Could not rename conversation")
        },
      },
    )
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next) setTitle(conversation.title ?? "")
        onOpenChange(next)
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Rename conversation</DialogTitle>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="flex flex-col gap-4">
          <Input
            autoFocus
            placeholder="Conversation title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
          />
          <Button type="submit" disabled={!title.trim() || renameConversation.isPending}>
            {renameConversation.isPending ? "Saving..." : "Save"}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  )
}
