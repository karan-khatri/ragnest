import { API_V1_URL, api, extractErrorMessage } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

import { getStoredRefreshToken, storeRefreshToken, useAuthStore } from "./store"

type TokenResponse = components["schemas"]["TokenResponse"]

export async function login(email: string, password: string): Promise<void> {
  const body = new URLSearchParams({ username: email, password })
  const response = await fetch(`${API_V1_URL}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body,
  })

  if (!response.ok) {
    throw new Error("Invalid email or password")
  }

  const tokens = (await response.json()) as TokenResponse
  storeRefreshToken(tokens.refresh_token)
  useAuthStore.getState().setAccessToken(tokens.access_token)

  await loadCurrentUser()
  useAuthStore.getState().setAuthenticated()
}

export async function register(email: string, password: string): Promise<void> {
  const response = await api.POST("/api/v1/auth/register", {
    body: { email, password },
  })

  if (response.error) {
    throw new Error(extractErrorMessage(response.error, "Could not create account"))
  }
}

/** Fetches the current user and stores it. Throws if the access token is invalid. */
export async function loadCurrentUser(): Promise<void> {
  const response = await api.GET("/api/v1/auth/me")
  if (response.error || !response.data?.data) {
    throw new Error(extractErrorMessage(response.error, "Could not load user profile"))
  }
  useAuthStore.getState().setUser(response.data.data)
}

/**
 * Attempts to restore a session on app load using the stored refresh token.
 * Returns true if the session was restored, false otherwise (caller should
 * redirect to /login in that case).
 */
export async function restoreSession(): Promise<boolean> {
  const refreshToken = getStoredRefreshToken()
  if (!refreshToken) return false

  try {
    const response = await fetch(`${API_V1_URL}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    })
    if (!response.ok) return false

    const tokens = (await response.json()) as TokenResponse
    storeRefreshToken(tokens.refresh_token)
    useAuthStore.getState().setAccessToken(tokens.access_token)

    await loadCurrentUser()
    useAuthStore.getState().setAuthenticated()
    return true
  } catch {
    return false
  }
}

export function logout(): void {
  useAuthStore.getState().setUnauthenticated()
}
