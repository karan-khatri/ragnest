"use client"

import { useEffect, useRef, useState } from "react"
import { FileText, Globe } from "lucide-react"
import ReactMarkdown from "react-markdown"
import remarkGfm from "remark-gfm"

import { LogoMark } from "@/components/brand/logo"
import { Alert } from "@/components/ui/alert"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Skeleton } from "@/components/ui/skeleton"
import type { SourceTarget } from "@/features/sources/types"

import type { Citation, Message } from "./api"
import { remarkCitations, SOURCE_HREF } from "./citation-markers"
import type { PipelineStageEvent } from "./stream"

interface MessageThreadProps {
  messages: Message[]
  streamingText: string | null
  streamingCitations?: Citation[]
  currentStage?: PipelineStageEvent | null
  isStreaming: boolean
  isLoading: boolean
  error: string | null
  /** Shown on the empty thread; picking one sends it as the first question. */
  suggestions?: readonly string[]
  onSuggestion?: (question: string) => void
  /** Opens a document source in the reader. Without it, sources aren't clickable. */
  onOpenSource?: OpenSource
}

type OpenSource = (source: SourceTarget) => void

const AUTO_SCROLL_THRESHOLD_PX = 80

export function MessageThread({
  messages,
  streamingText,
  streamingCitations = [],
  currentStage = null,
  isStreaming,
  isLoading,
  error,
  suggestions = [],
  onSuggestion,
  onOpenSource,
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
          <Skeleton className="ml-auto h-11 w-2/3 rounded-3xl" />
          <Skeleton className="h-28 w-full rounded-2xl" />
        </div>
      </div>
    )
  }

  if (messages.length === 0 && !isStreaming) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center px-6 pb-10 text-center">
        <LogoMark className="mb-6 size-11" />
        <h1 className="font-serif text-4xl leading-tight font-medium tracking-tight text-balance text-foreground sm:text-[2.6rem]">
          What do you want to look up?
        </h1>
        <p className="mt-3 max-w-md text-[15px] leading-relaxed text-pretty text-muted-foreground">
          Answers come from your documents, with the page they were found on.
        </p>
        {suggestions.length > 0 && onSuggestion ? (
          <ul className="mt-8 flex max-w-2xl flex-wrap justify-center gap-2">
            {suggestions.map((suggestion) => (
              <li key={suggestion}>
                <button
                  type="button"
                  onClick={() => onSuggestion(suggestion)}
                  className="rounded-full border border-border bg-card px-4 py-2 text-sm text-foreground/80 shadow-xs transition-colors hover:border-primary/40 hover:bg-accent hover:text-accent-foreground focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
                >
                  {suggestion}
                </button>
              </li>
            ))}
          </ul>
        ) : null}
      </div>
    )
  }

  return (
    <div ref={containerRef} onScroll={handleScroll} className="flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-9 px-6 py-10">
        {messages.map((message) => (
          <MessageBubble key={message.id} message={message} onOpenSource={onOpenSource} />
        ))}

        {isStreaming ? (
          <div>
            {currentStage && !streamingText ? (
              // Shown for the gap before the first answer token - can be a
              // genuinely long wait on CPU-only local inference, so this
              // says what's actually happening instead of a bare spinner.
              <div role="status" className="flex items-center gap-2.5 text-sm text-muted-foreground">
                <span className="relative flex size-2" aria-hidden="true">
                  <span className="absolute inline-flex size-full animate-ping rounded-full bg-primary/50" />
                  <span className="relative inline-flex size-2 rounded-full bg-primary" />
                </span>
                {currentStage.label}
              </div>
            ) : (
              <div className="answer">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>{streamingText || ""}</ReactMarkdown>
                <span
                  aria-hidden="true"
                  className="ml-0.5 inline-block h-[1.1em] w-[2px] translate-y-[3px] animate-pulse bg-primary align-baseline"
                />
                <span className="sr-only">Response is still generating.</span>
              </div>
            )}
            <CitationList citations={streamingCitations} onOpenSource={onOpenSource} />
          </div>
        ) : null}

        {error ? <Alert>Something went wrong generating this response: {error}</Alert> : null}
      </div>
    </div>
  )
}

function MessageBubble({ message, onOpenSource }: { message: Message; onOpenSource?: OpenSource }) {
  if (message.role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[82%] rounded-3xl rounded-br-lg bg-secondary px-5 py-3 text-[15px] leading-relaxed whitespace-pre-wrap text-secondary-foreground">
          {message.content}
        </div>
      </div>
    )
  }

  return (
    <div>
      <div className="answer">
        <Answer text={message.content} citations={message.citations ?? []} onOpenSource={onOpenSource} />
      </div>
      <CitationList citations={message.citations ?? []} onOpenSource={onOpenSource} />
      {message.llm_model ? (
        <p className="mt-3 text-xs text-muted-foreground/70">{message.llm_model}</p>
      ) : null}
    </div>
  )
}

/** The answer's text, with each "[2]" turned into a way to that passage. */
function Answer({
  text,
  citations,
  onOpenSource,
}: {
  text: string
  citations: Citation[]
  onOpenSource?: OpenSource
}) {
  const refs = new Set(citations.flatMap((c) => (c.cited && c.ref ? [c.ref] : [])))
  if (refs.size === 0) return <ReactMarkdown remarkPlugins={[remarkGfm]}>{text}</ReactMarkdown>

  return (
    <ReactMarkdown
      remarkPlugins={[remarkGfm, remarkCitations(refs)]}
      components={{
        a: ({ href, children, node: _node, ...props }) =>
          href?.startsWith(SOURCE_HREF) ? (
            <SourceMarker
              number={Number(href.slice(SOURCE_HREF.length))}
              citations={citations}
              onOpenSource={onOpenSource}
            />
          ) : (
            <a href={href} {...props}>
              {children}
            </a>
          ),
      }}
    >
      {text}
    </ReactMarkdown>
  )
}

function SourceMarker({
  number,
  citations,
  onOpenSource,
}: {
  number: number
  citations: Citation[]
  onOpenSource?: OpenSource
}) {
  const behind = citations.filter((c) => c.ref === number)
  const first = behind[0]
  const className =
    "mx-px inline-flex h-4 min-w-4 -translate-y-1.5 items-center justify-center rounded bg-mark px-1 font-sans text-[10px] leading-none font-semibold tabular-nums text-mark-foreground"
  const interactive =
    "cursor-pointer hover:ring-2 hover:ring-primary/40 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
  if (!first) return <span className={className}>{number}</span>

  const page = pageOf(first)
  const label = [`Source ${number}`, first.document, page ? `page ${page}` : null].filter(Boolean).join(", ")
  if (first.url) {
    return (
      <a
        href={first.url}
        target="_blank"
        rel="noopener noreferrer"
        aria-label={label}
        title={label}
        // Not styled as a link of the answer.
        className={`${className} ${interactive} !text-mark-foreground !no-underline`}
      >
        {number}
      </a>
    )
  }
  const target = targetOf(
    first,
    behind.flatMap((c) => (c.document_id === first.document_id && c.passage ? [c.passage] : [])),
  )
  if (!target || !onOpenSource) return <span className={className}>{number}</span>
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      onClick={() => onOpenSource({ ...target })}
      className={`${className} ${interactive}`}
    >
      {number}
    </button>
  )
}

/** The page a citation points at: the number printed in the book when the
 * backend knows it (page_label), otherwise the PDF page index. */
function pageOf(citation: Citation): string | null {
  if (citation.page_label) return citation.page_label
  return citation.page === null || citation.page === undefined ? null : String(citation.page)
}

function citationKey(citation: Citation): string {
  return citation.url ?? `${citation.document}|${pageOf(citation) ?? ""}|${citation.section ?? ""}`
}

/** The reader target for a citation, or null if it can't be opened: web results,
 * and answers saved before sources recorded their document. */
function targetOf(citation: Citation, passages: string[]): SourceTarget | null {
  if (!citation.document_id || !citation.page) return null
  return {
    documentId: citation.document_id,
    fileName: citation.document,
    page: citation.page,
    pageLabel: citation.page_label ?? null,
    section: citation.section,
    passages,
  }
}

interface SourceGroup {
  key: string
  citation: Citation
  passages: string[]
  /** The numbers the answer used for this place, if any. */
  refs: number[]
}

/** One entry per place in a document: the same section is often retrieved through
 * several chunks, and every chunk's text is marked in the reader. */
function groupByPlace(citations: Citation[]): SourceGroup[] {
  const groups = new Map<string, SourceGroup>()
  for (const citation of citations) {
    const key = `${citation.document_id ?? ""}|${citationKey(citation)}`
    const group = groups.get(key) ?? { key, citation, passages: [], refs: [] }
    if (citation.passage) group.passages.push(citation.passage)
    if (citation.cited && citation.ref && !group.refs.includes(citation.ref)) group.refs.push(citation.ref)
    groups.set(key, group)
  }
  return Array.from(groups.values())
}

/** The sources the answer cited, with whatever else was searched folded away.
 * When the answer cited nothing (or predates citing), every source is listed. */
function CitationList({ citations, onOpenSource }: { citations: Citation[]; onOpenSource?: OpenSource }) {
  const answerCited = citations.some((c) => c.cited)
  const used = groupByPlace(answerCited ? citations.filter((c) => c.cited) : citations)
  used.sort((a, b) => Math.min(...a.refs, Infinity) - Math.min(...b.refs, Infinity) || 0)
  const shown = new Set(used.map((group) => group.key))
  // A place with both a cited and an uncited chunk is listed once, as used.
  const others = answerCited
    ? groupByPlace(citations.filter((c) => !c.cited)).filter((group) => !shown.has(group.key))
    : []
  if (used.length === 0) return null

  return (
    <div className="mt-5">
      <p className="mb-2 text-xs font-medium text-muted-foreground">
        {used.length === 1 ? "Source" : `${used.length} sources`}
      </p>
      <SourceChips groups={used} onOpenSource={onOpenSource} />
      {others.length > 0 ? (
        <Collapsible className="mt-3">
          <CollapsibleTrigger className="w-auto justify-start gap-1 text-xs text-muted-foreground hover:text-foreground">
            Also searched ({others.length})
          </CollapsibleTrigger>
          <CollapsibleContent>
            <div className="pt-2">
              <SourceChips groups={others} onOpenSource={onOpenSource} />
            </div>
          </CollapsibleContent>
        </Collapsible>
      ) : null}
    </div>
  )
}

function SourceChips({ groups, onOpenSource }: { groups: SourceGroup[]; onOpenSource?: OpenSource }) {
  return (
    <ul className="flex flex-wrap gap-2">
      {groups.map(({ key, citation, passages, refs }) => {
        const target = targetOf(citation, passages)
        return (
          <li key={key} className="max-w-full">
            <SourceChip
              citation={citation}
              refs={refs}
              onOpen={target && onOpenSource ? () => onOpenSource({ ...target }) : undefined}
            />
          </li>
        )
      })}
    </ul>
  )
}

function SourceChip({
  citation,
  refs,
  onOpen,
}: {
  citation: Citation
  refs: number[]
  onOpen?: () => void
}) {
  const page = pageOf(citation)
  const isWeb = Boolean(citation.url)
  const Icon = isWeb ? Globe : FileText
  const detail = [citation.section, !isWeb ? `Relevance ${citation.score.toFixed(2)}` : null]
    .filter(Boolean)
    .join(" · ")

  const content = (
    <>
      {refs.length > 0 ? (
        <span className="shrink-0 font-semibold tabular-nums text-primary">
          {[...refs].sort((a, b) => a - b).join(", ")}
        </span>
      ) : null}
      <Icon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
      <span className="min-w-0 truncate font-medium text-foreground/90">{citation.document}</span>
      {page ? (
        <span className="shrink-0 rounded-md bg-mark px-1.5 py-0.5 text-[11px] leading-none font-semibold tabular-nums text-mark-foreground">
          p. {page}
        </span>
      ) : null}
    </>
  )
  const className =
    "inline-flex max-w-full items-center gap-2 rounded-xl border border-border bg-card px-2.5 py-1.5 text-xs shadow-xs"
  const interactive =
    "transition-colors hover:border-primary/40 hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"

  if (isWeb && citation.url) {
    return (
      <a
        href={citation.url}
        target="_blank"
        rel="noopener noreferrer"
        title={citation.url}
        className={`${className} ${interactive}`}
      >
        {content}
      </a>
    )
  }
  if (onOpen) {
    return (
      <button
        type="button"
        onClick={onOpen}
        title={detail || undefined}
        className={`${className} ${interactive} cursor-pointer text-left`}
      >
        {content}
      </button>
    )
  }
  return (
    <span title={detail || undefined} className={className}>
      {content}
    </span>
  )
}
