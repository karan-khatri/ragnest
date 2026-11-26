"use client"

import type React from "react"
import { useRef, useState } from "react"
import { ArrowUp, FileText, Loader2, Paperclip } from "lucide-react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { useConversation, useLlmModels, useUpdateConversationModel } from "@/features/chat/api"
import {
  useConversationDocuments,
  useInvalidateConversationDocuments,
  usePresignConversationUploads,
} from "@/features/documents/api"
import { DocumentStatusBadge } from "@/features/documents/status-badge"
import { uploadFileToS3, validatePdfFile } from "@/features/documents/upload"

interface ComposerProps {
  onSend: (content: string) => void
  disabled: boolean
  conversationId?: string
}

export function Composer({ onSend, disabled, conversationId }: ComposerProps) {
  const [value, setValue] = useState("")
  const textareaRef = useRef<HTMLTextAreaElement>(null)

  const isEmpty = value.trim().length === 0

  function autoResize() {
    const el = textareaRef.current
    if (!el) return
    el.style.height = "auto"
    el.style.height = `${Math.min(el.scrollHeight, 200)}px`
  }

  function submit() {
    if (isEmpty || disabled) return
    onSend(value.trim())
    setValue("")
    requestAnimationFrame(autoResize)
  }

  function handleKeyDown(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    // Respect IME composition (CJK) and Safari's unreliable final event.
    if (event.nativeEvent.isComposing || event.keyCode === 229) return
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault()
      submit()
    }
  }

  return (
    <div className="bg-gradient-to-t from-background from-70% to-transparent px-4 pt-2 pb-5">
      {conversationId ? <ConversationDocumentChips conversationId={conversationId} /> : null}
      <div className="mx-auto mb-2 flex w-full max-w-3xl justify-end px-1">
        {conversationId ? <ModelPicker conversationId={conversationId} disabled={disabled} /> : null}
      </div>
      <form
        className="mx-auto flex w-full max-w-3xl items-end gap-2 rounded-3xl border border-border bg-card p-2.5 shadow-[0_1px_2px_oklch(0.2_0.03_250/0.05),0_8px_24px_-8px_oklch(0.2_0.03_250/0.12)] transition-shadow focus-within:border-primary/50 focus-within:ring-3 focus-within:ring-ring/20"
        onSubmit={(e) => {
          e.preventDefault()
          submit()
        }}
      >
        {conversationId ? (
          <ConversationUploadButton conversationId={conversationId} disabled={disabled} />
        ) : null}
        <textarea
          ref={textareaRef}
          rows={1}
          value={value}
          disabled={disabled}
          onChange={(e) => {
            setValue(e.target.value)
            autoResize()
          }}
          onKeyDown={handleKeyDown}
          placeholder="Ask a question about your documents"
          className="max-h-[200px] min-h-[24px] flex-1 resize-none bg-transparent px-2 py-2 text-[15px] leading-relaxed text-foreground outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-60"
        />
        <Button
          type="submit"
          size="icon"
          disabled={isEmpty || disabled}
          aria-label="Send message"
          className="size-9 rounded-full disabled:bg-secondary disabled:text-muted-foreground"
        >
          {disabled ? (
            <Loader2 className="animate-spin" aria-hidden="true" />
          ) : (
            <ArrowUp aria-hidden="true" />
          )}
        </Button>
      </form>
      <p className="mx-auto mt-2.5 max-w-3xl px-1 text-center text-xs text-muted-foreground/70">
        Answers cite the pages they came from. Check the source before you rely on it.
      </p>
    </div>
  )
}

// Files attached here are private to this one conversation - they're never
// visible from the workspace-wide Documents page or other chats.
function ConversationUploadButton({
  conversationId,
  disabled,
}: {
  conversationId: string
  disabled: boolean
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [isUploading, setIsUploading] = useState(false)
  const presignUploads = usePresignConversationUploads(conversationId)
  const invalidateConversationDocuments = useInvalidateConversationDocuments(conversationId)

  async function handleFiles(fileList: FileList) {
    const files = Array.from(fileList)
    const invalid = files.map((file) => validatePdfFile(file)).find(Boolean)
    if (invalid) {
      toast.error(invalid)
      return
    }

    setIsUploading(true)
    try {
      const presigned = await presignUploads.mutateAsync(files.map((file) => file.name))
      await Promise.all(
        presigned.map((upload, index) =>
          uploadFileToS3(upload.upload_url, upload.upload_fields, files[index]),
        ),
      )
      invalidateConversationDocuments()
      toast.success(files.length > 1 ? "Files attached to this chat" : "File attached to this chat")
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not attach file")
    } finally {
      setIsUploading(false)
    }
  }

  return (
    <>
      <Button
        type="button"
        variant="ghost"
        size="icon"
        disabled={disabled || isUploading}
        onClick={() => inputRef.current?.click()}
        aria-label="Attach a PDF to this conversation"
        title="Attach a PDF to this conversation"
      >
        {isUploading ? (
          <Loader2 className="animate-spin" aria-hidden="true" />
        ) : (
          <Paperclip aria-hidden="true" />
        )}
      </Button>
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf,.pdf"
        multiple
        className="hidden"
        onChange={(e) => {
          if (e.target.files && e.target.files.length > 0) void handleFiles(e.target.files)
          e.target.value = ""
        }}
      />
    </>
  )
}

function ConversationDocumentChips({ conversationId }: { conversationId: string }) {
  const { data: documents } = useConversationDocuments(conversationId)

  if (!documents || documents.length === 0) return null

  return (
    <ul className="mx-auto mb-2 flex max-w-3xl flex-wrap gap-2 px-1">
      {documents.map((document) => (
        <li
          key={document.id}
          className="flex items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-xs text-foreground"
        >
          <FileText className="size-3 shrink-0 text-muted-foreground" aria-hidden="true" />
          <span className="max-w-40 truncate">{document.original_filename}</span>
          <DocumentStatusBadge status={document.status} />
        </li>
      ))}
    </ul>
  )
}

// A conversation's model can be changed at any point mid-chat - each new
// reply picks up whatever's selected here, past replies keep the model they
// were actually generated with (see MessageResponse.llm_provider/llm_model).
function ModelPicker({ conversationId, disabled }: { conversationId: string; disabled: boolean }) {
  const { data: conversation } = useConversation(conversationId)
  const { data: models } = useLlmModels()
  const updateModel = useUpdateConversationModel()

  if (!models || models.length === 0) return null

  const current =
    models.find(
      (option) =>
        option.provider === conversation?.llm_provider && option.model === conversation?.llm_model,
    ) ?? models[0]
  const optionKey = (option: { provider: string; model: string }) => `${option.provider}/${option.model}`

  function handleValueChange(value: unknown) {
    if (typeof value !== "string") return
    const option = models!.find((o) => optionKey(o) === value)
    if (!option || optionKey(option) === optionKey(current)) return
    updateModel.mutate(
      { conversationId, llmProvider: option.provider, llmModel: option.model },
      {
        onError: (error) => {
          toast.error(error instanceof Error ? error.message : "Could not change the model")
        },
      },
    )
  }

  return (
    <Select
      items={models.map((option) => ({ label: option.label, value: optionKey(option) }))}
      value={optionKey(current)}
      onValueChange={handleValueChange}
    >
      <SelectTrigger
        disabled={disabled || updateModel.isPending}
        className="h-auto w-auto gap-1 rounded-full border-border bg-card px-2.5 py-1 text-xs font-medium text-muted-foreground hover:bg-secondary hover:text-foreground [&_svg]:size-3"
      >
        <SelectValue />
      </SelectTrigger>
      <SelectContent align="end">
        {models.map((option) => (
          <SelectItem key={optionKey(option)} value={optionKey(option)}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}
