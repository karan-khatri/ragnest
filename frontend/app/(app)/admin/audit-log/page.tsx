"use client"

import { Badge } from "@/components/ui/badge"
import { Skeleton } from "@/components/ui/skeleton"
import { useAuditLog } from "@/features/admin/api"
import { useAuthStore } from "@/features/auth/store"

export default function AuditLogPage() {
  const currentUser = useAuthStore((state) => state.user)
  const { data: entries, isLoading, error } = useAuditLog()

  if (currentUser && !currentUser.permissions.includes("platform.users.manage")) {
    return (
      <div className="mx-auto w-full max-w-2xl px-6 py-8">
        <p className="text-sm text-muted-foreground">
          You don&apos;t have access to this page.
        </p>
      </div>
    )
  }

  return (
    <div className="mx-auto w-full max-w-4xl px-6 py-8">
      <h1 className="mb-1 text-lg font-semibold tracking-tight text-foreground">Audit Log</h1>
      <p className="mb-6 text-sm text-muted-foreground">
        Every role grant and revoke, platform-wide and per-workspace. Most recent first.
      </p>

      {isLoading ? (
        <div className="flex flex-col gap-2">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : error ? (
        <p className="text-sm text-destructive">
          {error instanceof Error ? error.message : "Could not load the audit log."}
        </p>
      ) : entries?.length === 0 ? (
        <p className="text-sm text-muted-foreground">No role changes recorded yet.</p>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-border bg-card text-left text-xs text-muted-foreground uppercase">
                <th className="px-4 py-2 font-medium">When</th>
                <th className="px-4 py-2 font-medium">Action</th>
                <th className="px-4 py-2 font-medium">Role</th>
                <th className="px-4 py-2 font-medium">Target user</th>
                <th className="px-4 py-2 font-medium">Actor</th>
                <th className="px-4 py-2 font-medium">Workspace</th>
              </tr>
            </thead>
            <tbody>
              {entries?.map((entry) => (
                <tr key={entry.id} className="border-b border-border/60 last:border-0">
                  <td className="px-4 py-3 text-muted-foreground">
                    {new Date(entry.created_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-3">
                    <Badge variant={entry.action === "granted" ? "success" : "destructive"}>
                      {entry.action}
                    </Badge>
                  </td>
                  <td className="px-4 py-3 text-foreground">{entry.role_name}</td>
                  <td className="px-4 py-3 text-muted-foreground">{entry.target_user_id}</td>
                  <td className="px-4 py-3 text-muted-foreground">{entry.actor_id ?? "—"}</td>
                  <td className="px-4 py-3 text-muted-foreground">{entry.workspace_id ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
