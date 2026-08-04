"use client"

import { Suspense } from "react"
import { useSearchParams } from "next/navigation"
import { CheckCircle2 } from "lucide-react"

import { AuthPageShell } from "@/features/auth/auth-page-shell"
import { LoginForm } from "@/features/auth/login-form"

function LoginPageContent() {
  const searchParams = useSearchParams()
  const registeredEmail = searchParams.get("registered")

  return (
    <AuthPageShell>
      {registeredEmail ? (
        <div className="mb-4 flex w-full max-w-sm items-start gap-2 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-2.5 text-sm text-emerald-600 dark:text-emerald-400">
          <CheckCircle2 className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          <span>Account created — log in to continue.</span>
        </div>
      ) : null}
      <LoginForm defaultEmail={registeredEmail ?? ""} />
    </AuthPageShell>
  )
}

export default function LoginPage() {
  return (
    <Suspense>
      <LoginPageContent />
    </Suspense>
  )
}
