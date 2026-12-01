"use client"

import { Analytics } from "@vercel/analytics/next"
import { usePathname } from "next/navigation"

// Admin pages are internal/operator-only traffic, not real user behavior -
// tracking them would add noise that has nothing to do with the product
// experience being measured, so <Analytics /> never mounts while the pathname
// is under /admin.
const EXCLUDED_PREFIX = "/admin"

export function RouteAnalytics() {
  const pathname = usePathname()
  if (pathname?.startsWith(EXCLUDED_PREFIX)) {
    return null
  }

  return <Analytics />
}
