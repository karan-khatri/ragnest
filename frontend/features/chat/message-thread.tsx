"use client"

import { useEffect, useRef, useState } from "react"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"

import { Skeleton } from "@/components/ui/skeleton"

import type { Message } from "./api"

interface MessageThreadProps {
  messages: Message[]
  streamingText: string | null
  isStreaming: boolean
  isLoading: boolean
  error: string | null
}

const AUTO_SCROLL_THRESHOLD_PX = 80

export function MessageThread({
  messages,
  streamingText,
  isStreaming,
  isLoading,
  error,
}: MessageThreadProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const [autoScroll, setAutoScroll] = useState(true)

  useEffect(() => {
    if (!autoScroll) return
    const el = containerRef.current
    if (!el) return
    el.scrollTop = el.scrollHeight
  }, [messages, streamingText, autoScroll])

  function handleScroll() {
    const el = containerRef.current
    if (!el) return
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight
    setAutoScroll(distanceFromBottom < AUTO_SCROLL_THRESHOLD_PX)
  }

  if (isLoading) {
    return (
      <div className="flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 px-6 py-10">
          <Skeleton className="ml-auto h-12 w-2/3 rounded-2xl" />
          <Skeleton className="h-24 w-full rounded-xl" />
        </div>
      </div>
    )
  }

  if (messages.length === 0 && !isStreaming) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center px-6 text-center">
        <p className="text-lg font-medium text-foreground">Ask about your documents</p>
        <p className="mt-1 max-w-sm text-sm text-muted-foreground">
          RagNest answers using the PDFs you&apos;ve uploaded. Try asking a question below.
        </p>
      </div>
    )
  }

  return (
    <div ref={containerRef} onScroll={handleScroll} className="flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-8 px-6 py-10">
        {messages.map((message) => (
          <MessageBubble key={message.id} message={message} />
        ))}

        {isStreaming ? (
          <div className="text-[15px] leading-7 text-foreground/90">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{streamingText || ""}</ReactMarkdown>
            <span
              aria-hidden="true"
              className="ml-0.5 inline-block h-[1.1em] w-[2px] translate-y-[2px] animate-pulse bg-primary align-baseline"
            />
            <span className="sr-only">Response is still generating.</span>
          </div>
        ) : null}

        {error ? (
          <div
            role="alert"
            className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-sm text-destructive"
          >
            Something went wrong generating this response: {error}
          </div>
        ) : null}
      </div>
    </div>
  )
}

function MessageBubble({ message }: { message: Message }) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[80%] rounded-2xl rounded-br-md border border-primary/25 bg-primary/10 px-4 py-3 text-sm leading-relaxed whitespace-pre-wrap text-foreground">
          {message.content}
        </div>
      </div>
    )
  }

  return (
    <div className="text-[15px] leading-7 text-foreground/90">
      <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
    </div>
  )
}
