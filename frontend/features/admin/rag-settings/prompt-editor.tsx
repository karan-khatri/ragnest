"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { useCreatePromptTemplate, usePromptTemplates } from "@/features/admin/api"

interface PromptEditorProps {
  role: "system" | "rewrite" | "compression"
  label: string
  /** The currently-active template's id (RagSettings' system_prompt_id/
   * rewrite_prompt_id/compression_prompt_id) and content, or null/undefined
   * if none is set yet. */
  activeTemplateId: string | null | undefined
  activeContent: string | null | undefined
  /** Activates a different existing (or newly-created) template id - the
   * caller is responsible for actually PATCHing rag-settings with it. */
  onActivate: (templateId: string) => void
}

/**
 * Lets an admin pick an existing prompt version for this role, or write a
 * brand-new one - saving a new one creates a fresh PromptTemplate row
 * (never mutates an existing version, see PromptTemplate's docstring) and
 * immediately activates it via onActivate().
 */
export function PromptEditor({ role, label, activeTemplateId, activeContent, onActivate }: PromptEditorProps) {
  const { data: templates } = usePromptTemplates(role)
  const createTemplate = useCreatePromptTemplate()
  const [isEditing, setIsEditing] = useState(false)
  const [draftContent, setDraftContent] = useState("")
  const [draftName, setDraftName] = useState(label)

  function startEditing() {
    setDraftContent(activeContent ?? "")
    setDraftName(label)
    setIsEditing(true)
  }

  async function handleSaveNewVersion() {
    if (!draftContent.trim()) {
      toast.error("Prompt content can't be empty")
      return
    }
    try {
      const created = await createTemplate.mutateAsync({ role, name: draftName || label, content: draftContent })
      onActivate(created.id)
      setIsEditing(false)
      toast.success("New prompt version created and activated")
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not save prompt")
    }
  }

  if (isEditing) {
    return (
      <div className="flex flex-col gap-2 rounded-lg border border-border p-3">
        <textarea
          value={draftContent}
          onChange={(e) => setDraftContent(e.target.value)}
          rows={6}
          placeholder={`Write the ${label.toLowerCase()}...`}
          className="w-full resize-y rounded-md border border-input bg-transparent p-2 font-mono text-xs outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
        />
        <div className="flex items-center justify-end gap-2">
          <Button variant="outline" size="sm" onClick={() => setIsEditing(false)} disabled={createTemplate.isPending}>
            Cancel
          </Button>
          <Button size="sm" onClick={() => void handleSaveNewVersion()} disabled={createTemplate.isPending}>
            {createTemplate.isPending ? "Saving..." : "Save as new version"}
          </Button>
        </div>
      </div>
    )
  }

  return (
    <div className="flex items-center gap-2">
      <Select
        value={activeTemplateId ?? null}
        onValueChange={(value) => {
          if (typeof value === "string") onActivate(value)
        }}
      >
        <SelectTrigger className="flex-1">
          <SelectValue placeholder="No prompt set">
            {templates?.find((t) => t.id === activeTemplateId)
              ? `${templates.find((t) => t.id === activeTemplateId)!.name} (v${templates.find((t) => t.id === activeTemplateId)!.version})`
              : undefined}
          </SelectValue>
        </SelectTrigger>
        <SelectContent>
          {templates?.map((template) => (
            <SelectItem key={template.id} value={template.id}>
              {template.name} (v{template.version})
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <Button variant="outline" size="sm" onClick={startEditing}>
        Edit
      </Button>
    </div>
  )
}
