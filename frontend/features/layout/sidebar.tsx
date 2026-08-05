"use client"

import Link from "next/link"
import { usePathname, useRouter } from "next/navigation"
import {
  ChevronsUpDown,
  FileText,
  ListOrdered,
  LogOut,
  MessageSquare,
  Plus,
  Settings,
  Shield,
  User,
} from "lucide-react"

import { Avatar, AvatarFallback } from "@/components/ui/avatar"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Skeleton } from "@/components/ui/skeleton"
import { useConversations } from "@/features/chat/api"
import { logout } from "@/features/auth/api"
import { useAuthStore } from "@/features/auth/store"
import { WorkspaceSwitcher } from "@/features/workspaces/workspace-switcher"
import { useWorkspaceStore } from "@/features/workspaces/store"
import { deriveConversationTitle, formatRelativeTime } from "@/lib/utils"

const navItems = [
  { label: "Chat", href: "/chat", icon: MessageSquare },
  { label: "Documents", href: "/documents", icon: FileText },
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
            ...(user?.roles.includes("platform_admin")
              ? [
                  { label: "Admin", href: "/admin/users", icon: Shield },
                  { label: "RAG Settings", href: "/admin/rag-settings", icon: Settings },
                  { label: "Audit Log", href: "/admin/audit-log", icon: ListOrdered },
                ]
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
            {conversations.map((conversation) => {
              const active = pathname === `/chat/${conversation.id}`
              return (
                <li key={conversation.id}>
                  <Link
                    href={`/chat/${conversation.id}`}
                    aria-current={active ? "true" : undefined}
                    className={
                      active
                        ? "flex items-center gap-2 rounded-lg bg-sidebar-accent px-3 py-2 text-sidebar-accent-foreground"
                        : "flex items-center gap-2 rounded-lg px-3 py-2 text-muted-foreground transition-colors hover:bg-sidebar-accent/60 hover:text-sidebar-foreground"
                    }
                  >
                    <span className="min-w-0 flex-1 truncate text-sm">
                      {deriveConversationTitle(conversation.title)}
                    </span>
                    <span className="shrink-0 text-xs text-muted-foreground/70">
                      {formatRelativeTime(conversation.updated_at)}
                    </span>
                  </Link>
                </li>
              )
            })}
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
