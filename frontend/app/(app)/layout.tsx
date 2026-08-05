"use client"

import { useEffect, useState } from "react"
import { useRouter } from "next/navigation"
import { Loader2 } from "lucide-react"

import { restoreSession } from "@/features/auth/api"
import { useAuthStore } from "@/features/auth/store"
import { Sidebar } from "@/features/layout/sidebar"

export default function AppLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  const router = useRouter()
  const status = useAuthStore((state) => state.status)
  const [checking, setChecking] = useState(status !== "authenticated")

  useEffect(() => {
    if (status === "authenticated") {
      setChecking(false)
      return
    }

    let cancelled = false
    void restoreSession().then((restored) => {
      if (cancelled) return
      setChecking(false)
      if (!restored) {
        router.replace("/login")
      }
    })
    return () => {
      cancelled = true
    }
    // Only re-run if auth status transitions away from "authenticated" (e.g. logout).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status])

  if (checking) {
    return (
      <div className="flex h-svh items-center justify-center bg-background">
        <Loader2 className="size-6 animate-spin text-muted-foreground" aria-hidden="true" />
      </div>
    )
  }

  if (status !== "authenticated") {
    return null
  }

  return (
    <div className="flex h-svh overflow-hidden bg-background">
      <Sidebar />
      <main className="flex min-w-0 flex-1 flex-col overflow-y-auto">{children}</main>
    </div>
  )
}
