import { API_V1_URL, api, extractErrorMessage } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"
import { queryClient } from "@/lib/query-client"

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
  // Must read the refresh token before setUnauthenticated() below, which
  // clears it from storage as part of resetting local state.
  const refreshToken = getStoredRefreshToken()

  useAuthStore.getState().setUnauthenticated()
  queryClient.clear()

  if (refreshToken) {
    // Best-effort and not awaited: local state is already cleared above
    // regardless of whether this succeeds. This additionally revokes the
    // token server-side (POST /auth/logout) so a copy of it captured before
    // logout (e.g. via XSS - see TECHNICAL.md's storage tradeoff note)
    // can't still be redeemed for a new session after the user logs out.
    void fetch(`${API_V1_URL}/auth/logout`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    }).catch(() => {})
  }
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  const response = await api.POST("/api/v1/auth/change-password", {
    body: { current_password: currentPassword, password: newPassword },
  })

  if (response.error) {
    throw new Error(extractErrorMessage(response.error, "Could not change password"))
  }

  // The backend revokes every other refresh token on a successful password
  // change (see docs/DECISIONS.md) - this device's own session should end
  // too, so the user re-authenticates with the new password everywhere.
  logout()
}
