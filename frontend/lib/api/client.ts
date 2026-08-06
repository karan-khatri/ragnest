import createClient, { type Middleware } from "openapi-fetch"

import { getStoredRefreshToken, storeRefreshToken, useAuthStore } from "@/features/auth/store"
import { queryClient } from "@/lib/query-client"

import type { components, paths } from "./schema"

export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8123"
export const API_V1_URL = `${API_BASE_URL}/api/v1`

// baseUrl is the bare origin, not API_V1_URL: the generated `paths` type keys
// (schema.d.ts) are the full FastAPI route paths including "/api/v1", since
// that's genuinely how the router is mounted — there's no relative-path
// "servers" entry to strip it. Raw (untyped) fetch calls elsewhere in this
// app still use API_V1_URL directly (login, refresh, SSE streaming).
export const api = createClient<paths>({ baseUrl: API_BASE_URL })

type TokenResponse = components["schemas"]["TokenResponse"]

let refreshPromise: Promise<string | null> | null = null

async function doRefresh(): Promise<string | null> {
  const refreshToken = getStoredRefreshToken()
  if (!refreshToken) return null

  const response = await fetch(`${API_V1_URL}/auth/refresh`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: refreshToken }),
  })
  if (!response.ok) return null

  const data = (await response.json()) as TokenResponse
  storeRefreshToken(data.refresh_token)
  useAuthStore.getState().setAccessToken(data.access_token)
  return data.access_token
}

// Deduped here (not per-caller) so the REST 401 middleware below and the SSE
// chat stream (features/chat/stream.ts, which can't go through openapi-fetch
// middleware) share a single in-flight refresh instead of each rotating the
// refresh token independently if a request and an open stream 401 together.
export async function refreshAccessToken(): Promise<string | null> {
  if (!refreshPromise) {
    refreshPromise = doRefresh().finally(() => {
      refreshPromise = null
    })
  }
  return refreshPromise
}

// Injects the bearer token on every request, and on a 401 performs exactly
// one silent refresh + retry before giving up and clearing the session.
// See frontend/TECHNICAL.md "Auth & token storage".
const authMiddleware: Middleware = {
  async onRequest({ request }) {
    const token = useAuthStore.getState().accessToken
    if (token) {
      request.headers.set("Authorization", `Bearer ${token}`)
    }
    return request
  },
  async onResponse({ request, response }) {
    if (response.status !== 401) return response

    const newToken = await refreshAccessToken()
    if (!newToken) {
      useAuthStore.getState().setUnauthenticated()
      queryClient.clear()
      return response
    }

    const retryHeaders = new Headers(request.headers)
    retryHeaders.set("Authorization", `Bearer ${newToken}`)
    return fetch(new Request(request, { headers: retryHeaders }))
  },
}

api.use(authMiddleware)

/** Extracts a human-readable message from any RagNest APIResponse-shaped error body. */
export function extractErrorMessage(error: unknown, fallback: string): string {
  if (
    error &&
    typeof error === "object" &&
    "message" in error &&
    typeof (error as { message: unknown }).message === "string"
  ) {
    return (error as { message: string }).message
  }
  return fallback
}

/**
 * Unwraps an openapi-fetch response through this app's APIResponse envelope
 * (`{ data: { data: T }, ... }`), throwing `fallback` (or the backend's own
 * message, if present) on either a request error or a missing/null payload.
 * Collapses the `if (response.error || !response.data?.data) { throw ... }
 * return response.data.data` block that used to be duplicated at every
 * call site across features/*​/api.ts.
 */
export function unwrap<T>(
  response: { data?: { data?: T | null } | null; error?: unknown },
  fallback: string,
): T {
  if (response.error || response.data?.data == null) {
    throw new Error(extractErrorMessage(response.error, fallback))
  }
  return response.data.data
}

/**
 * Same as unwrap(), for endpoints whose success payload is legitimately
 * `null` (APIResponse[None]) - only a request error is a failure here, not
 * a null/absent data field.
 */
export function unwrapVoid(response: { data?: unknown; error?: unknown }, fallback: string): void {
  if (response.error) {
    throw new Error(extractErrorMessage(response.error, fallback))
  }
}
