"use client"

import * as React from "react"
import { Eye, EyeOff } from "lucide-react"

import { Input } from "@/components/ui/input"
import { cn } from "@/lib/utils"

interface PasswordInputProps extends React.ComponentProps<"input"> {
  /** Controlled visibility - e.g. register's confirm-password field mirrors
   * its main password field's toggle instead of having its own. Omit for a
   * normal self-contained toggle (login, change-password). */
  visible?: boolean
  onVisibleChange?: (visible: boolean) => void
  /** Hides the toggle button entirely - for a field that's shown/hidden by
   * another field's toggle and shouldn't offer a second, redundant one. */
  hideToggle?: boolean
}

/** An Input with a show/hide toggle - the exact behavior login/register
 * password fields need, factored out so both stay in sync instead of
 * carrying two copies of the same toggle logic. */
function PasswordInput({
  className,
  visible: visibleProp,
  onVisibleChange,
  hideToggle,
  ...props
}: PasswordInputProps) {
  const [internalVisible, setInternalVisible] = React.useState(false)
  const visible = visibleProp ?? internalVisible

  function toggle() {
    const next = !visible
    if (onVisibleChange) onVisibleChange(next)
    else setInternalVisible(next)
  }

  return (
    <div className="relative">
      <Input type={visible ? "text" : "password"} className={cn(hideToggle ? undefined : "pr-10", className)} {...props} />
      {hideToggle ? null : (
        <button
          type="button"
          onClick={toggle}
          className="absolute inset-y-0 right-0 flex w-10 items-center justify-center text-muted-foreground transition-colors hover:text-foreground"
          aria-label={visible ? "Hide password" : "Show password"}
        >
          {visible ? <EyeOff className="size-4" aria-hidden="true" /> : <Eye className="size-4" aria-hidden="true" />}
        </button>
      )}
    </div>
  )
}

export { PasswordInput }
