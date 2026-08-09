"use client"

import { useEffect, useRef, useState } from "react"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"

import { Alert } from "@/components/ui/alert"
import { Skeleton } from "@/components/ui/skeleton"

import type { Citation, Message } from "./api"
import type { PipelineStageEvent } from "./stream"

interface MessageThreadProps {
  messages: Message[]
  streamingText: string | null
  streamingCitations?: Citation[]
  currentStage?: PipelineStageEvent | null
  isStreaming: boolean
  isLoading: boolean
  error: string | null
}

const AUTO_SCROLL_THRESHOLD_PX = 80

export function MessageThread({
  messages,
  streamingText,
  streamingCitations = [],
  currentStage = null,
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
            {currentStage && !streamingText ? (
              // Shown for the gap before the first answer token - can be a
              // genuinely long wait on CPU-only local inference, so this
              // says what's actually happening instead of a bare spinner.
              <div role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
                <span className="size-1.5 shrink-0 animate-pulse rounded-full bg-primary" aria-hidden="true" />
                {currentStage.label}
              </div>
            ) : (
              <>
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{streamingText || ""}</ReactMarkdown>
                <span
                  aria-hidden="true"
                  className="ml-0.5 inline-block h-[1.1em] w-[2px] translate-y-[2px] animate-pulse bg-primary align-baseline"
                />
                <span className="sr-only">Response is still generating.</span>
              </>
            )}
            <CitationList citations={streamingCitations} />
          </div>
        ) : null}

        {error ? <Alert>Something went wrong generating this response: {error}</Alert> : null}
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
      <CitationList citations={message.citations ?? []} />
      {message.llm_model ? (
        <p className="mt-2 text-xs text-muted-foreground/70">{message.llm_model}</p>
      ) : null}
    </div>
  )
}

function CitationList({ citations }: { citations: Citation[] }) {
  if (citations.length === 0) return null

  return (
    <div className="mt-3 flex flex-col gap-1.5 border-t border-border/60 pt-3">
      <p className="text-xs font-medium text-muted-foreground">Sources</p>
      <ul className="flex flex-col gap-1">
        {citations.map((citation, index) => (
          <li key={index} className="text-xs text-muted-foreground">
            <span className="font-medium text-foreground/80">{citation.document}</span>
            {citation.page !== null ? ` · Page ${citation.page}` : ""}
            {citation.section ? ` · ${citation.section}` : ""}
            {` · Score ${citation.score.toFixed(2)}`}
          </li>
        ))}
      </ul>
    </div>
  )
}
