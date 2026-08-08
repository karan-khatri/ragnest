import { cn } from "@/lib/utils"

/** Inline (unboxed) error text for a failed data-fetching query - the plain-
 * text counterpart to `Alert` (which is for form-submission errors, boxed).
 * Extracts the backend's own message when available, matching the
 * `err instanceof Error ? err.message : fallback` check every query-error
 * site in this app already needs. */
export function QueryError({
  error,
  fallback,
  className,
}: {
  error: unknown
  fallback: string
  className?: string
}) {
  return (
    <p className={cn("text-sm text-destructive", className)}>
      {error instanceof Error ? error.message : fallback}
    </p>
  )
}
