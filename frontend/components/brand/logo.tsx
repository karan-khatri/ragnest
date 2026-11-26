import { cn } from "@/lib/utils"

/** A page with one highlighted line: what RagNest does (answers that point at
 * the exact line of a source). Teal tile, white page, marker-yellow line. */
export function LogoMark({ className }: { readonly className?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      className={cn("size-8", className)}
      role="img"
      aria-label="RagNest"
    >
      <rect width="32" height="32" rx="9" className="fill-primary" />
      <path
        d="M10 7.5h8.2L23 12.3V24a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 9 24V9A1.5 1.5 0 0 1 10 7.5Z"
        fill="white"
        fillOpacity="0.96"
      />
      <path d="M18.2 7.5v3.3a1.5 1.5 0 0 0 1.5 1.5H23" fill="none" className="stroke-primary" strokeOpacity="0.35" strokeWidth="1.2" />
      <rect x="11.5" y="14.5" width="9" height="3" rx="1" className="fill-mark" />
      <rect x="11.5" y="19.5" width="6" height="1.6" rx="0.8" className="fill-primary" fillOpacity="0.28" />
    </svg>
  )
}

export function Wordmark({ className }: { readonly className?: string }) {
  return (
    <span className={cn("flex items-center gap-2.5", className)}>
      <LogoMark className="size-7" />
      <span className="font-serif text-[1.35rem] leading-none font-semibold tracking-tight">RagNest</span>
    </span>
  )
}
