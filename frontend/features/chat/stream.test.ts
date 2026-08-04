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
})
