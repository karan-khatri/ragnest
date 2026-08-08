import * as React from "react"

import { cn } from "@/lib/utils"

/** Boxed, bordered alert - used for form-level errors (login/register/change-
 * password/chat streaming errors). For an inline query-load error (no box),
 * use `QueryError` instead - they're deliberately different treatments. */
function Alert({
  className,
  variant = "destructive",
  ...props
}: React.ComponentProps<"div"> & { variant?: "destructive" }) {
  return (
    <div
      role="alert"
      data-slot="alert"
      data-variant={variant}
      className={cn(
        "rounded-lg border px-3 py-2 text-sm",
        variant === "destructive" && "border-destructive/30 bg-destructive/10 text-destructive",
        className,
      )}
      {...props}
    />
  )
}

export { Alert }
