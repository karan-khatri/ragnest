import { fetchEventSource } from "@microsoft/fetch-event-source"

import { useAuthStore } from "@/features/auth/store"
import { API_V1_URL } from "@/lib/api/client"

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

/**
 * Streams a RAG response for a new message via SSE.
 *
 * Native EventSource can't send an Authorization header, which this endpoint
 * requires, so this uses fetch-based SSE instead. See frontend/TECHNICAL.md
 * "Streaming chat" for why. The backend's wire format is documented in the
 * root README's "Chat / RAG" section: `data: "<json-encoded-chunk>"` per
 * token, one named `event: citations` line carrying a JSON array right
 * before the end, terminated by a literal `data: [DONE]` (not JSON-encoded).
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
  const token = useAuthStore.getState().accessToken

  try {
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
        if (!response.ok) {
          throw new Error(`Failed to start response stream (${response.status})`)
        }
      },
      onmessage(event) {
        if (event.event === "citations") {
          try {
            onCitations?.(JSON.parse(event.data) as Citation[])
          } catch {
            // Ignore malformed citations rather than aborting the whole stream.
          }
          return
        }
        if (event.data === "[DONE]") {
          onDone()
          return
        }
        try {
          onChunk(JSON.parse(event.data) as string)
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
  } catch (err) {
    onError(err instanceof Error ? err : new Error("Stream error"))
  }
}
