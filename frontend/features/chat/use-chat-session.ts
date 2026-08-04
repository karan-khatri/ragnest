"use client"

import { useCallback, useRef, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"

import { type Citation, type Message, useConversation } from "./api"
import { streamMessage } from "./stream"

export function useChatSession(conversationId: string | null) {
  const queryClient = useQueryClient()
  const { data: conversation, isLoading } = useConversation(conversationId)
  const [pendingUserMessage, setPendingUserMessage] = useState<string | null>(null)
  const [streamingText, setStreamingText] = useState<string | null>(null)
  const [streamingCitations, setStreamingCitations] = useState<Citation[]>([])
  const [isStreaming, setIsStreaming] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  const sendMessage = useCallback(
    (content: string) => {
      if (!conversationId || isStreaming || content.trim().length === 0) return

      setError(null)
      setPendingUserMessage(content)
      setStreamingText("")
      setStreamingCitations([])
      setIsStreaming(true)

      const controller = new AbortController()
      abortRef.current = controller

      void streamMessage({
        conversationId,
        content,
        signal: controller.signal,
        onChunk: (chunk) => setStreamingText((prev) => (prev ?? "") + chunk),
        onCitations: (citations) => setStreamingCitations(citations),
        onDone: () => {
          setIsStreaming(false)
          setPendingUserMessage(null)
          setStreamingText(null)
          setStreamingCitations([])
          void queryClient.invalidateQueries({ queryKey: ["conversations", conversationId] })
          void queryClient.invalidateQueries({ queryKey: ["conversations"] })
        },
        onError: (err) => {
          setIsStreaming(false)
          setError(err.message)
        },
      })
    },
    [conversationId, isStreaming, queryClient],
  )

  const messages: Message[] = [...(conversation?.messages ?? [])]
  if (pendingUserMessage !== null) {
    messages.push({
      id: "optimistic-user",
      role: "user",
      content: pendingUserMessage,
      citations: null,
      created_at: new Date().toISOString(),
    })
  }

  return {
    messages,
    streamingText,
    streamingCitations,
    isStreaming,
    error,
    isLoading,
    sendMessage,
  }
}
