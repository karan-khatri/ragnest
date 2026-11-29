import { fetchEventSource } from "@microsoft/fetch-event-source"

import { useAuthStore } from "@/features/auth/store"
import { API_V1_URL, extractErrorMessage, refreshAccessToken } from "@/lib/api/client"
import { queryClient } from "@/lib/query-client"

import type { Citation } from "./api"

export interface PipelineStageEvent {
  stage: string
  label: string
}

interface StreamMessageOptions {
  conversationId: string
  content: string
  onChunk: (chunk: string) => void
  onStage?: (stage: PipelineStageEvent) => void
  onCitations?: (citations: Citation[]) => void
  onDone: () => void
  onError: (error: Error) => void
  signal?: AbortSignal
}

type StreamCallbacks = Pick<StreamMessageOptions, "onChunk" | "onStage" | "onCitations" | "onDone" | "onError">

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
        // Prefer the backend's own explanation (e.g. "the AI pipeline isn't
        // configured yet") over a bare status code.
        const body: unknown = await response.json().catch(() => null)
        throw new Error(extractErrorMessage(body, `Failed to start response stream (${response.status})`))
      }
    },
    onmessage(event) {
      if (event.event === "stage") {
        try {
          callbacks.onStage?.(JSON.parse(event.data) as PipelineStageEvent)
        } catch {
          // Ignore a malformed stage event rather than aborting the whole stream.
        }
        return
      }
      if (event.event === "citations") {
        try {
          callbacks.onCitations?.(JSON.parse(event.data) as Citation[])
        } catch {
          // Ignore malformed citations rather than aborting the whole stream.
        }
        return
      }
      if (event.event === "error") {
        // Generation itself failed server-side (e.g. the LLM request timed
        // out with zero tokens ever produced) - the pipeline still sends
        // [DONE] right after this, so don't throw here; just surface the
        // message and let the normal done-handling clean up state below.
        try {
          const { message } = JSON.parse(event.data) as { message: string }
          callbacks.onError(new Error(message))
        } catch {
          callbacks.onError(new Error("Something went wrong generating a response."))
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
 * root README's "Chat / RAG" section: zero or more named `event: stage`
 * lines (one per pipeline step, before any answer text - see
 * PipelineStage in services/rag.py for the exact stage keys), then
 * `data: "<json-encoded-chunk>"` per answer token, an optional named
 * `event: error` line (generation failed server-side - e.g. an LLM
 * request that timed out with zero tokens produced) carrying
 * `{message}`, one named `event: citations` line carrying a JSON array
 * right before the end, terminated by a literal `data: [DONE]` (not
 * JSON-encoded) - sent even after an error, so onDone always still runs.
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
  onStage,
  onCitations,
  onDone,
  onError,
  signal,
}: StreamMessageOptions): Promise<void> {
  const callbacks: StreamCallbacks = { onChunk, onStage, onCitations, onDone, onError }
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
