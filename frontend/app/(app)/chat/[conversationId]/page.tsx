"use client"

import { Suspense, useCallback, useEffect, useRef, useState } from "react"
import { useParams, useRouter, useSearchParams } from "next/navigation"

import { Composer } from "@/features/chat/composer"
import { MessageThread } from "@/features/chat/message-thread"
import { useChatSession } from "@/features/chat/use-chat-session"
import { SourcePanel } from "@/features/sources/source-panel"
import type { SourceTarget } from "@/features/sources/types"

function ConversationPageContent() {
  const params = useParams<{ conversationId: string }>()
  const searchParams = useSearchParams()
  const router = useRouter()
  const conversationId = params.conversationId

  const { messages, streamingText, streamingCitations, currentStage, isStreaming, error, isLoading, sendMessage } =
    useChatSession(conversationId)

  const autoSentRef = useRef(false)

  // Remembered with its conversation, so switching chats closes the reader.
  const [opened, setOpened] = useState<{ conversationId: string; target: SourceTarget } | null>(null)
  const source = opened?.conversationId === conversationId ? opened.target : null
  const closeSource = useCallback(() => setOpened(null), [])

  useEffect(() => {
    const pending = searchParams.get("send")
    if (pending && !autoSentRef.current) {
      autoSentRef.current = true
      sendMessage(pending)
      router.replace(`/chat/${conversationId}`)
    }
    // Only run once on mount to consume the pending ?send= param.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <div className="flex min-h-0 flex-1">
      <div className="flex min-w-0 flex-1 flex-col">
        <MessageThread
          messages={messages}
          streamingText={streamingText}
          streamingCitations={streamingCitations}
          currentStage={currentStage}
          isStreaming={isStreaming}
          isLoading={isLoading}
          error={error}
          onOpenSource={(target) => setOpened({ conversationId, target })}
        />
        <Composer onSend={sendMessage} disabled={isStreaming} conversationId={conversationId} />
      </div>
      {source ? <SourcePanel target={source} onClose={closeSource} /> : null}
    </div>
  )
}

export default function ConversationPage() {
  return (
    <Suspense>
      <ConversationPageContent />
    </Suspense>
  )
}
