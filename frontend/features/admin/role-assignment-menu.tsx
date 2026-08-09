"use client"

import { ChevronDown } from "lucide-react"

import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"

interface RoleAssignmentMenuProps {
  /** "Platform roles" or "Workspace roles" - shown in the menu label. */
  scopeLabel: string
  roles: { name: string; rank: number }[]
  grantedRoleNames: string[]
  /** The acting user's own rank in this scope - null means no role at all
   * in this scope, which can't manage any role. */
  myRank: number | null
  disabled: boolean
  pending: boolean
  onToggle: (roleName: string, currentlyGranted: boolean) => void
  emptyMessage: string
}

/** The "Roles" dropdown shared by the platform Users page and a workspace's
 * Members list - identical shape (trigger, senior-rank guard per item,
 * empty state), differing only in which role scope is being managed. */
export function RoleAssignmentMenu({
  scopeLabel,
  roles,
  grantedRoleNames,
  myRank,
  disabled,
  pending,
  onToggle,
  emptyMessage,
}: RoleAssignmentMenuProps) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        render={
          <Button variant="outline" size="sm" disabled={disabled} className="gap-1">
            Roles
            <ChevronDown className="size-3.5" aria-hidden="true" />
          </Button>
        }
      />
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuGroup>
          <DropdownMenuLabel>
            {scopeLabel}{" "}
            {myRank !== null ? <span className="text-muted-foreground/70">(your rank: {myRank})</span> : null}
          </DropdownMenuLabel>
          {roles.length === 0 ? (
            <p className="px-2 py-1.5 text-xs text-muted-foreground">{emptyMessage}</p>
          ) : (
            roles.map((role) => {
              const granted = grantedRoleNames.includes(role.name)
              const tooSenior = myRank === null || role.rank <= myRank
              return (
                <DropdownMenuCheckboxItem
                  key={role.name}
                  checked={granted}
                  disabled={pending || tooSenior}
                  title={tooSenior ? "You can't manage a role at or above your own rank" : undefined}
                  onCheckedChange={() => onToggle(role.name, granted)}
                >
                  {role.name} <span className="text-muted-foreground/70">(rank {role.rank})</span>
                </DropdownMenuCheckboxItem>
              )
            })
          )}
        </DropdownMenuGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
