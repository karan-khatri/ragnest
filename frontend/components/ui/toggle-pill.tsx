import { cn } from "@/lib/utils"

/** A small rounded toggle button - used for the permission-pill pickers on
 * the Roles page (both the create-role form and each existing role card). */
function TogglePill({
  active,
  className,
  ...props
}: React.ComponentProps<"button"> & { active: boolean }) {
  return (
    <button
      type="button"
      data-slot="toggle-pill"
      className={cn(
        "rounded-full border px-2.5 py-1 text-xs font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-60",
        active
          ? "border-primary/40 bg-primary/10 text-primary"
          : "border-border text-muted-foreground hover:bg-secondary",
        className,
      )}
      {...props}
    />
  )
}

export { TogglePill }
