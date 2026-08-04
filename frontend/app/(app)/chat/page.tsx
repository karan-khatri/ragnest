"use client"

import { useState } from "react"
import { useRouter } from "next/navigation"

import { useCreateConversation } from "@/features/chat/api"
import { Composer } from "@/features/chat/composer"
import { MessageThread } from "@/features/chat/message-thread"
import { useWorkspaceStore } from "@/features/workspaces/store"

export default function NewChatPage() {
  const router = useRouter()
  const activeWorkspaceId = useWorkspaceStore((state) => state.activeWorkspaceId)
  const createConversation = useCreateConversation()
  const [isStarting, setIsStarting] = useState(false)

  async function handleSend(content: string) {
    if (!activeWorkspaceId) return
    setIsStarting(true)
    try {
      const conversation = await createConversation.mutateAsync(activeWorkspaceId)
      router.push(`/chat/${conversation.id}?send=${encodeURIComponent(content)}`)
    } catch {
      setIsStarting(false)
    }
  }

  return (
    <>
      <MessageThread
        messages={[]}
        streamingText={null}
        isStreaming={false}
        isLoading={false}
        error={null}
      />
      <Composer onSend={handleSend} disabled={isStarting || !activeWorkspaceId} />
    </>
  )
}
