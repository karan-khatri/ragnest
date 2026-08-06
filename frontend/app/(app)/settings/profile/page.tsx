"use client"

import { ChangePasswordForm } from "@/features/auth/change-password-form"
import { useAuthStore } from "@/features/auth/store"

export default function ProfilePage() {
  const user = useAuthStore((state) => state.user)

  return (
    <div className="mx-auto w-full max-w-2xl px-6 py-8">
      <h1 className="mb-6 text-lg font-semibold tracking-tight text-foreground">Profile</h1>

      {user ? (
        <div className="rounded-xl border border-border bg-card p-6">
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
            <dt className="text-muted-foreground">Email</dt>
            <dd className="text-foreground">{user.email}</dd>

            <dt className="text-muted-foreground">Roles</dt>
            <dd className="text-foreground capitalize">
              {user.roles.length > 0 ? user.roles.join(", ") : "user"}
            </dd>

            <dt className="text-muted-foreground">Member since</dt>
            <dd className="text-foreground">
              {new Date(user.created_at).toLocaleDateString(undefined, {
                year: "numeric",
                month: "long",
                day: "numeric",
              })}
            </dd>
          </dl>
        </div>
      ) : null}

      <div className="mt-6 rounded-xl border border-border bg-card p-6">
        <h2 className="mb-4 text-sm font-semibold tracking-tight text-foreground">
          Change password
        </h2>
        <ChangePasswordForm />
      </div>
    </div>
  )
}
