"use client"

import type React from "react"
import { useRef, useState } from "react"
import { ArrowUp, Check, ChevronDown, FileText, Loader2, Paperclip } from "lucide-react"
import { toast } from "sonner"

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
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
    <div className="border-t border-border bg-background px-4 py-4">
      {conversationId ? <ConversationDocumentChips conversationId={conversationId} /> : null}
      <div className="mx-auto mb-2 flex w-full max-w-3xl justify-end px-1">
        {conversationId ? <ModelPicker conversationId={conversationId} disabled={disabled} /> : null}
      </div>
      <form
        className="mx-auto flex w-full max-w-3xl items-end gap-2 rounded-xl border border-border bg-card p-2.5 focus-within:border-ring/60"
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
          placeholder="Ask about your documents..."
          className="max-h-[200px] min-h-[24px] flex-1 resize-none bg-transparent px-2 py-1.5 text-sm leading-relaxed text-foreground outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={isEmpty || disabled}
          aria-label="Send message"
          className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground transition-colors hover:bg-primary/90 disabled:cursor-not-allowed disabled:bg-secondary disabled:text-muted-foreground"
        >
          {disabled ? (
            <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          ) : (
            <ArrowUp className="size-4" aria-hidden="true" />
          )}
        </button>
      </form>
      <p className="mx-auto mt-2 max-w-3xl px-1 text-center text-xs text-muted-foreground/70">
        RagNest answers are grounded in your uploaded documents
        {conversationId ? " and any files attached to this chat" : ""}.
      </p>
    </div>
  )
}

// Files attached here are private to this one conversation - they're never
// visible from the workspace-wide Documents page or other chats. See
// docs/DECISIONS.md "Frontend implementation" for the scoping model.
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
      <button
        type="button"
        disabled={disabled || isUploading}
        onClick={() => inputRef.current?.click()}
        aria-label="Attach a PDF to this conversation"
        title="Attach a PDF to this conversation"
        className="flex size-8 shrink-0 items-center justify-center rounded-lg text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60"
      >
        {isUploading ? (
          <Loader2 className="size-4 animate-spin" aria-hidden="true" />
        ) : (
          <Paperclip className="size-4" aria-hidden="true" />
        )}
      </button>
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

  function handleSelect(option: { provider: string; model: string }) {
    if (option.provider === current.provider && option.model === current.model) return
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
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          disabled={disabled || updateModel.isPending}
          className="flex items-center gap-1 rounded-full border border-border bg-card px-2.5 py-1 text-xs font-medium text-muted-foreground transition-colors hover:bg-secondary hover:text-foreground disabled:cursor-not-allowed disabled:opacity-60"
        >
          {current.label}
          <ChevronDown className="size-3" aria-hidden="true" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {models.map((option) => (
          <DropdownMenuItem
            key={`${option.provider}/${option.model}`}
            onClick={() => handleSelect(option)}
          >
            {option.provider === current.provider && option.model === current.model ? (
              <Check className="size-4" />
            ) : (
              <span className="size-4" />
            )}
            <span className="min-w-0 flex-1 truncate">{option.label}</span>
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}
