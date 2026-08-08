import * as React from "react"

import { cn } from "@/lib/utils"

/** The `<textarea>` counterpart to `Input` - same border/focus treatment.
 * Not used by the chat composer, which is deliberately borderless/auto-
 * resizing and not styled like a standard form field. */
function Textarea({ className, ...props }: React.ComponentProps<"textarea">) {
  return (
    <textarea
      data-slot="textarea"
      className={cn(
        "w-full resize-y rounded-md border border-input bg-transparent p-2 text-sm outline-none transition-colors placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50",
        className,
      )}
      {...props}
    />
  )
}

export { Textarea }
