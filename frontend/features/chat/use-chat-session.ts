"use client"

import { useCallback, useRef, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"

import { type Citation, type Message, useConversation } from "./api"
import { streamMessage, type PipelineStageEvent } from "./stream"

export function useChatSession(conversationId: string | null) {
  const queryClient = useQueryClient()
  const { data: conversation, isLoading } = useConversation(conversationId)
  const [pendingUserMessage, setPendingUserMessage] = useState<string | null>(null)
  const [streamingText, setStreamingText] = useState<string | null>(null)
  const [streamingCitations, setStreamingCitations] = useState<Citation[]>([])
  const [currentStage, setCurrentStage] = useState<PipelineStageEvent | null>(null)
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
      setCurrentStage(null)
      setIsStreaming(true)

      const controller = new AbortController()
      abortRef.current = controller

      void streamMessage({
        conversationId,
        content,
        signal: controller.signal,
        onStage: (stage) => setCurrentStage(stage),
        // The first answer token means generation is actively producing
        // text, not just "about to start" - clear the stage indicator so
        // it doesn't sit stale next to real streamed content.
        onChunk: (chunk) => {
          setCurrentStage(null)
          setStreamingText((prev) => (prev ?? "") + chunk)
        },
        onCitations: (citations) => setStreamingCitations(citations),
        onDone: () => {
          setIsStreaming(false)
          setPendingUserMessage(null)
          setStreamingText(null)
          setStreamingCitations([])
          setCurrentStage(null)
          void queryClient.invalidateQueries({ queryKey: ["conversations", conversationId] })
          void queryClient.invalidateQueries({ queryKey: ["conversations"] })
        },
        onError: (err) => {
          setIsStreaming(false)
          setCurrentStage(null)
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
    currentStage,
    isStreaming,
    error,
    isLoading,
    sendMessage,
  }
}
