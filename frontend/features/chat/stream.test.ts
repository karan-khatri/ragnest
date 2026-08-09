import { beforeEach, describe, expect, it, vi } from "vitest"

import { useAuthStore } from "@/features/auth/store"

import { streamMessage } from "./stream"

function sseResponse(lines: string[]): Response {
  const body = lines.map((line) => `${line}\n\n`).join("")
  const encoder = new TextEncoder()
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(encoder.encode(body))
      controller.close()
    },
  })
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  })
}

describe("streamMessage", () => {
  beforeEach(() => {
    useAuthStore.setState({ accessToken: "token-123", user: null, status: "authenticated" })
  })

  it("accumulates chunks in order and calls onDone at the [DONE] terminator", async () => {
    const fetchMock = vi.fn(async () =>
      sseResponse([
        `data: ${JSON.stringify("Hello ")}`,
        `data: ${JSON.stringify("world")}`,
        "data: [DONE]",
      ]),
    )
    vi.stubGlobal("fetch", fetchMock)

    const chunks: string[] = []
    let done = false

    await streamMessage({
      conversationId: "conv-1",
      content: "hi",
      onChunk: (chunk) => chunks.push(chunk),
      onDone: () => {
        done = true
      },
      onError: (err) => {
        throw err
      },
    })

    expect(chunks).toEqual(["Hello ", "world"])
    expect(done).toBe(true)

    vi.unstubAllGlobals()
  })

  it("routes the named citations event to onCitations, separately from text chunks", async () => {
    const citationsPayload = [{ document: "policy.pdf", page: 4, section: "Authentication", score: 0.94 }]
    const fetchMock = vi.fn(async () =>
      sseResponse([
        `data: ${JSON.stringify("The answer")}`,
        `event: citations\ndata: ${JSON.stringify(citationsPayload)}`,
        "data: [DONE]",
      ]),
    )
    vi.stubGlobal("fetch", fetchMock)

    const chunks: string[] = []
    let receivedCitations: unknown = null

    await streamMessage({
      conversationId: "conv-1",
      content: "hi",
      onChunk: (chunk) => chunks.push(chunk),
      onCitations: (citations) => {
        receivedCitations = citations
      },
      onDone: () => {},
      onError: (err) => {
        throw err
      },
    })

    expect(chunks).toEqual(["The answer"])
    expect(receivedCitations).toEqual(citationsPayload)

    vi.unstubAllGlobals()
  })

  it("routes named stage events to onStage, in order, separately from text chunks and citations", async () => {
    const fetchMock = vi.fn(async () =>
      sseResponse([
        `event: stage\ndata: ${JSON.stringify({ stage: "rewrite", label: "Understanding your question…" })}`,
        `event: stage\ndata: ${JSON.stringify({ stage: "retrieve", label: "Searching your documents…" })}`,
        `data: ${JSON.stringify("The answer")}`,
        "data: [DONE]",
      ]),
    )
    vi.stubGlobal("fetch", fetchMock)

    const stages: string[] = []
    const chunks: string[] = []

    await streamMessage({
      conversationId: "conv-1",
      content: "hi",
      onStage: (stage) => stages.push(stage.stage),
      onChunk: (chunk) => chunks.push(chunk),
      onDone: () => {},
      onError: (err) => {
        throw err
      },
    })

    expect(stages).toEqual(["rewrite", "retrieve"])
    expect(chunks).toEqual(["The answer"])

    vi.unstubAllGlobals()
  })

  it("reports a failed connection via onError", async () => {
    const fetchMock = vi.fn(async () => new Response(null, { status: 500 }))
    vi.stubGlobal("fetch", fetchMock)

    let capturedError: Error | null = null

    await streamMessage({
      conversationId: "conv-1",
      content: "hi",
      onChunk: () => {
        throw new Error("should not receive chunks")
      },
      onDone: () => {
        throw new Error("should not complete")
      },
      onError: (err) => {
        capturedError = err
      },
    })

    expect(capturedError).not.toBeNull()

    vi.unstubAllGlobals()
  })

  it("refreshes an expired access token and retries the stream once instead of failing", async () => {
    useAuthStore.setState({ accessToken: "expired-token", user: null, status: "authenticated" })
    window.localStorage.setItem("ragnest.refreshToken", "refresh-abc")

    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString()
      if (url.includes("/auth/refresh")) {
        return new Response(
          JSON.stringify({ access_token: "fresh-token", refresh_token: "refresh-def" }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        )
      }
      // Reject the stream open unless it's using the refreshed token.
      const authHeader = new Headers(init?.headers).get("Authorization")
      if (authHeader !== "Bearer fresh-token") {
        return new Response(null, { status: 401 })
      }
      return sseResponse([`data: ${JSON.stringify("hi")}`, "data: [DONE]"])
    })
    vi.stubGlobal("fetch", fetchMock)

    const chunks: string[] = []
    let done = false

    await streamMessage({
      conversationId: "conv-1",
      content: "hi",
      onChunk: (chunk) => chunks.push(chunk),
      onDone: () => {
        done = true
      },
      onError: (err) => {
        throw err
      },
    })

    expect(chunks).toEqual(["hi"])
    expect(done).toBe(true)
    expect(useAuthStore.getState().accessToken).toBe("fresh-token")

    vi.unstubAllGlobals()
    window.localStorage.removeItem("ragnest.refreshToken")
  })
})
