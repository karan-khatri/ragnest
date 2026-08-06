import { fetchEventSource } from "@microsoft/fetch-event-source"

import { useAuthStore } from "@/features/auth/store"
import { API_V1_URL, refreshAccessToken } from "@/lib/api/client"
import { queryClient } from "@/lib/query-client"

import type { Citation } from "./api"

interface StreamMessageOptions {
  conversationId: string
  content: string
  onChunk: (chunk: string) => void
  onCitations?: (citations: Citation[]) => void
  onDone: () => void
  onError: (error: Error) => void
  signal?: AbortSignal
}

type StreamCallbacks = Pick<StreamMessageOptions, "onChunk" | "onCitations" | "onDone">

/** Thrown from onopen when the access token was already expired when the stream opened. */
class ExpiredTokenError extends Error {}

async function openStream(
  conversationId: string,
  content: string,
  token: string | null,
  callbacks: StreamCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  await fetchEventSource(`${API_V1_URL}/conversations/${conversationId}/messages`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ content }),
    signal,
    openWhenHidden: true,
    async onopen(response) {
      if (response.status === 401) {
        throw new ExpiredTokenError()
      }
      if (!response.ok) {
        throw new Error(`Failed to start response stream (${response.status})`)
      }
    },
    onmessage(event) {
      if (event.event === "citations") {
        try {
          callbacks.onCitations?.(JSON.parse(event.data) as Citation[])
        } catch {
          // Ignore malformed citations rather than aborting the whole stream.
        }
        return
      }
      if (event.data === "[DONE]") {
        callbacks.onDone()
        return
      }
      try {
        callbacks.onChunk(JSON.parse(event.data) as string)
      } catch {
        // Ignore a malformed chunk rather than aborting the whole stream.
      }
    },
    onerror(err) {
      // Rethrow: fetch-event-source retries the connection unless onerror
      // throws, and retrying here would silently resend the same message.
      throw err instanceof Error ? err : new Error("Stream error")
    },
  })
}

/**
 * Streams a RAG response for a new message via SSE.
 *
 * Native EventSource can't send an Authorization header, which this endpoint
 * requires, so this uses fetch-based SSE instead. See frontend/TECHNICAL.md
 * "Streaming chat" for why. The backend's wire format is documented in the
 * root README's "Chat / RAG" section: `data: "<json-encoded-chunk>"` per
 * token, one named `event: citations` line carrying a JSON array right
 * before the end, terminated by a literal `data: [DONE]` (not JSON-encoded).
 *
 * This bypasses the openapi-fetch client entirely, so it can't reuse that
 * client's 401-refresh-and-retry middleware (lib/api/client.ts). A stream
 * opened with an already-expired access token (e.g. a chat tab left open past
 * the token's TTL) is refreshed and retried here, once, instead of just
 * failing.
 */
export async function streamMessage({
  conversationId,
  content,
  onChunk,
  onCitations,
  onDone,
  onError,
  signal,
}: StreamMessageOptions): Promise<void> {
  const callbacks: StreamCallbacks = { onChunk, onCitations, onDone }
  try {
    const token = useAuthStore.getState().accessToken
    try {
      await openStream(conversationId, content, token, callbacks, signal)
    } catch (err) {
      if (!(err instanceof ExpiredTokenError)) throw err
      const newToken = await refreshAccessToken()
      if (!newToken) {
        useAuthStore.getState().setUnauthenticated()
        queryClient.clear()
        throw new Error("Your session has expired. Please log in again.")
      }
      await openStream(conversationId, content, newToken, callbacks, signal)
    }
  } catch (err) {
    onError(err instanceof Error ? err : new Error("Stream error"))
  }
}
