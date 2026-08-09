"use client"

import { Suspense, useEffect, useRef } from "react"
import { useParams, useRouter, useSearchParams } from "next/navigation"

import { Composer } from "@/features/chat/composer"
import { MessageThread } from "@/features/chat/message-thread"
import { useChatSession } from "@/features/chat/use-chat-session"

function ConversationPageContent() {
  const params = useParams<{ conversationId: string }>()
  const searchParams = useSearchParams()
  const router = useRouter()
  const conversationId = params.conversationId

  const { messages, streamingText, streamingCitations, currentStage, isStreaming, error, isLoading, sendMessage } =
    useChatSession(conversationId)

  const autoSentRef = useRef(false)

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
    <>
      <MessageThread
        messages={messages}
        streamingText={streamingText}
        streamingCitations={streamingCitations}
        currentStage={currentStage}
        isStreaming={isStreaming}
        isLoading={isLoading}
        error={error}
      />
      <Composer onSend={sendMessage} disabled={isStreaming} conversationId={conversationId} />
    </>
  )
}

export default function ConversationPage() {
  return (
    <Suspense>
      <ConversationPageContent />
    </Suspense>
  )
}
