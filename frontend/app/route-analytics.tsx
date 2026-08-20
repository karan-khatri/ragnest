"use client"

import { Analytics } from "@vercel/analytics/next"
import { usePathname } from "next/navigation"
import Script from "next/script"

// Admin pages are internal/operator-only traffic, not real user behavior -
// tracking them would pollute both Vercel Analytics and Hotjar session data
// with noise that has nothing to do with the product experience being
// measured. Neither <Analytics /> nor the Hotjar <Script /> ever mounts
// while the pathname is under /admin.
const EXCLUDED_PREFIX = "/admin"

export function RouteAnalytics() {
  const pathname = usePathname()
  if (pathname?.startsWith(EXCLUDED_PREFIX)) {
    return null
  }

  return (
    <>
      <Analytics />
      <Script async src="https://t.contentsquare.net/uxa/caec894f69b60.js" strategy="afterInteractive" />
    </>
  )
}
