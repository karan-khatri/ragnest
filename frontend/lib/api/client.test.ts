import { beforeEach, describe, expect, it, vi } from "vitest"

import { useAuthStore } from "@/features/auth/store"

import { api, unwrap, unwrapVoid } from "./client"

function normalizeRequest(input: RequestInfo | URL, init?: RequestInit): Request {
  return input instanceof Request ? input : new Request(input, init)
}

describe("api client auth middleware", () => {
  beforeEach(() => {
    localStorage.clear()
    useAuthStore.setState({ accessToken: "expired-token", user: null, status: "authenticated" })
    localStorage.setItem("ragnest.refreshToken", "old-refresh-token")
  })

  it("retries exactly once with a refreshed token after a 401", async () => {
    let meCallCount = 0

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = normalizeRequest(input, init)

      if (request.url.includes("/auth/refresh")) {
        return new Response(
          JSON.stringify({
            access_token: "fresh-token",
            refresh_token: "fresh-refresh-token",
            token_type: "bearer",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        )
      }

      if (request.url.includes("/auth/me")) {
        meCallCount += 1
        if (request.headers.get("Authorization") === "Bearer fresh-token") {
          return new Response(
            JSON.stringify({
              success: true,
              message: "ok",
              data: { id: "1", email: "a@example.com", role: "user", created_at: "2024-01-01T00:00:00Z" },
            }),
            { status: 200, headers: { "Content-Type": "application/json" } },
          )
        }
        return new Response(
          JSON.stringify({ success: false, message: "Not authenticated" }),
          { status: 401, headers: { "Content-Type": "application/json" } },
        )
      }

      throw new Error(`Unexpected fetch to ${request.url}`)
    })

    vi.stubGlobal("fetch", fetchMock)

    // openapi-fetch captures `globalThis.fetch` once at client-creation time
    // (module import, before this stub exists), so the initial request must
    // be pointed at the mock explicitly; the middleware's own refresh/retry
    // calls use a dynamically-resolved bare `fetch` and pick up the stub fine.
    const response = await api.GET("/api/v1/auth/me", { fetch: fetchMock })

    expect(response.data?.data?.email).toBe("a@example.com")
    expect(useAuthStore.getState().accessToken).toBe("fresh-token")
    // Once with the stale token (401), once retried with the fresh one.
    expect(meCallCount).toBe(2)

    vi.unstubAllGlobals()
  })

  it("clears the session when the refresh token is also invalid", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const request = normalizeRequest(input, init)

      if (request.url.includes("/auth/refresh")) {
        return new Response(JSON.stringify({ success: false, message: "Invalid refresh token" }), {
          status: 401,
        })
      }

      if (request.url.includes("/auth/me")) {
        return new Response(JSON.stringify({ success: false, message: "Not authenticated" }), {
          status: 401,
        })
      }

      throw new Error(`Unexpected fetch to ${request.url}`)
    })

    vi.stubGlobal("fetch", fetchMock)

    await api.GET("/api/v1/auth/me", { fetch: fetchMock })

    expect(useAuthStore.getState().status).toBe("unauthenticated")
    expect(useAuthStore.getState().accessToken).toBeNull()

    vi.unstubAllGlobals()
  })
})

describe("unwrap", () => {
  it("returns the payload when the response has no error and non-null data", () => {
    const result = unwrap({ data: { data: { id: "1" } } }, "fallback")
    expect(result).toEqual({ id: "1" })
  })

  it("throws the backend's own message when the response has an error", () => {
    expect(() => unwrap({ error: { message: "Not found" } }, "fallback")).toThrow("Not found")
  })

  it("throws the fallback message when data is null despite no error", () => {
    expect(() => unwrap({ data: { data: null } }, "Could not load thing")).toThrow(
      "Could not load thing",
    )
  })

  it("throws the fallback message when data is entirely absent", () => {
    expect(() => unwrap({}, "Could not load thing")).toThrow("Could not load thing")
  })
})

describe("unwrapVoid", () => {
  it("does not throw when the response has no error", () => {
    expect(() => unwrapVoid({}, "fallback")).not.toThrow()
  })

  it("does not throw even when data is null - null is a legitimate success payload", () => {
    expect(() => unwrapVoid({ data: { data: null } }, "fallback")).not.toThrow()
  })

  it("throws when the response has an error", () => {
    expect(() => unwrapVoid({ error: { message: "Forbidden" } }, "fallback")).toThrow("Forbidden")
  })
})
