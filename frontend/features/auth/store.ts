"use client"

import { create } from "zustand"

export interface AuthUser {
  id: string
  email: string
  roles: string[]
  // Resolved platform permissions and rank (lower = more senior, null = no
  // platform role) - the UI must gate on these, not on role names, since
  // any role (including seeded ones) can be renamed, re-ranked, or deleted.
  permissions: string[]
  platform_rank: number | null
  created_at: string
}

interface AuthState {
  accessToken: string | null
  user: AuthUser | null
  status: "idle" | "authenticated" | "unauthenticated"
  setAccessToken: (token: string) => void
  setUser: (user: AuthUser) => void
  setAuthenticated: () => void
  setUnauthenticated: () => void
}

export const useAuthStore = create<AuthState>((set) => ({
  accessToken: null,
  user: null,
  status: "idle",
  setAccessToken: (accessToken) => set({ accessToken }),
  setUser: (user) => set({ user }),
  setAuthenticated: () => set({ status: "authenticated" }),
  setUnauthenticated: () => {
    storeRefreshToken(null)
    set({ accessToken: null, user: null, status: "unauthenticated" })
  },
}))

const REFRESH_TOKEN_KEY = "ragnest.refreshToken"

export function getStoredRefreshToken(): string | null {
  if (typeof window === "undefined") return null
  return window.localStorage.getItem(REFRESH_TOKEN_KEY)
}

export function storeRefreshToken(token: string | null): void {
  if (typeof window === "undefined") return
  if (token) {
    window.localStorage.setItem(REFRESH_TOKEN_KEY, token)
  } else {
    window.localStorage.removeItem(REFRESH_TOKEN_KEY)
  }
}
