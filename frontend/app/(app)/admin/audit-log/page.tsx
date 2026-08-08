"use client"

import { AccessDenied } from "@/components/ui/access-denied"
import { Badge } from "@/components/ui/badge"
import { QueryError } from "@/components/ui/query-error"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useAuditLog } from "@/features/admin/api"
import { useAuthStore } from "@/features/auth/store"

export default function AuditLogPage() {
  const currentUser = useAuthStore((state) => state.user)
  const { data: entries, isLoading, error } = useAuditLog()

  if (currentUser && !currentUser.permissions.includes("platform.users.manage")) {
    return <AccessDenied />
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
        <QueryError error={error} fallback="Could not load the audit log." />
      ) : entries?.length === 0 ? (
        <p className="text-sm text-muted-foreground">No role changes recorded yet.</p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>When</TableHead>
              <TableHead>Action</TableHead>
              <TableHead>Role</TableHead>
              <TableHead>Target user</TableHead>
              <TableHead>Actor</TableHead>
              <TableHead>Workspace</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {entries?.map((entry) => (
              <TableRow key={entry.id}>
                <TableCell className="text-muted-foreground">
                  {new Date(entry.created_at).toLocaleString()}
                </TableCell>
                <TableCell>
                  <Badge variant={entry.action === "granted" ? "success" : "destructive"}>
                    {entry.action}
                  </Badge>
                </TableCell>
                <TableCell className="text-foreground">{entry.role_name}</TableCell>
                <TableCell className="text-muted-foreground">{entry.target_user_id}</TableCell>
                <TableCell className="text-muted-foreground">{entry.actor_id ?? "—"}</TableCell>
                <TableCell className="text-muted-foreground">{entry.workspace_id ?? "—"}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  )
}
