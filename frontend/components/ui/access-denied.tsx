/** Shown by permission-gated pages (admin/*, AI Pipeline) when the current
 * user lacks the permission the page requires. The gate itself is still
 * enforced server-side on every request this page makes - this is only
 * about not rendering controls the user couldn't use anyway. */
export function AccessDenied() {
  return (
    <div className="mx-auto w-full max-w-2xl px-6 py-8">
      <p className="text-sm text-muted-foreground">You don&apos;t have access to this page.</p>
    </div>
  )
}
