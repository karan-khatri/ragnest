"use client"

import { useEffect, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import {
  type ModelProvider,
  useCreateModelProvider,
  useUpdateModelProvider,
} from "@/features/admin/api"

// Kept in sync with the backend's _PROVIDERS_BY_KIND (services/rag_settings.py) -
// the server re-validates this regardless, this is just so the picker only
// ever offers combinations that will actually be accepted.
const PROVIDERS_BY_KIND: Record<string, string[]> = {
  llm: ["ollama", "grok"],
  embedding: ["ollama", "sentence_transformers"],
  reranker: ["cross_encoder"],
}

interface ProviderModalProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** Present = editing that provider. Absent = creating a new one. */
  provider?: ModelProvider | null
  /** Pre-selects a kind when opened from a specific section (create mode only). */
  defaultKind?: string
}

interface FormState {
  kind: string
  provider: string
  model_name: string
  display_name: string
  base_url: string
  secret_env_var: string
}

function emptyForm(defaultKind: string): FormState {
  return {
    kind: defaultKind,
    provider: PROVIDERS_BY_KIND[defaultKind]?.[0] ?? "",
    model_name: "",
    display_name: "",
    base_url: "",
    secret_env_var: "",
  }
}

function formFromProvider(provider: ModelProvider): FormState {
  return {
    kind: provider.kind,
    provider: provider.provider,
    model_name: provider.model_name,
    display_name: provider.display_name ?? "",
    base_url: provider.base_url ?? "",
    secret_env_var: provider.secret_env_var ?? "",
  }
}

export function ProviderModal({ open, onOpenChange, provider, defaultKind = "llm" }: ProviderModalProps) {
  const isEditing = provider != null
  const [form, setForm] = useState<FormState>(() => emptyForm(defaultKind))
  const createProvider = useCreateModelProvider()
  const updateProvider = useUpdateModelProvider()
  const isPending = createProvider.isPending || updateProvider.isPending

  useEffect(() => {
    if (!open) return
    setForm(provider ? formFromProvider(provider) : emptyForm(defaultKind))
  }, [open, provider, defaultKind])

  function field<K extends keyof FormState>(key: K, value: FormState[K]) {
    setForm((prev) => ({ ...prev, [key]: value }))
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (!form.provider || !form.model_name.trim()) {
      toast.error("Provider and model name are required")
      return
    }

    try {
      if (isEditing) {
        // Only send fields that actually changed - PATCH semantics treat an
        // explicit null as "clear it" vs. an absent key as "leave alone"
        // (see UpdateModelProviderRequest's docstring), so an untouched
        // optional field must not be sent as an accidental empty-string.
        const original = formFromProvider(provider)
        const changes: Record<string, string | null> = {}
        if (form.provider !== original.provider) changes.provider = form.provider
        if (form.model_name !== original.model_name) changes.model_name = form.model_name
        if (form.display_name !== original.display_name) changes.display_name = form.display_name || null
        if (form.base_url !== original.base_url) changes.base_url = form.base_url || null
        if (form.secret_env_var !== original.secret_env_var) {
          changes.secret_env_var = form.secret_env_var || null
        }
        if (Object.keys(changes).length > 0) {
          await updateProvider.mutateAsync({ providerId: provider.id, changes })
        }
      } else {
        await createProvider.mutateAsync({
          kind: form.kind,
          provider: form.provider,
          model_name: form.model_name,
          display_name: form.display_name || undefined,
          base_url: form.base_url || undefined,
          secret_env_var: form.secret_env_var || undefined,
        })
      }
      toast.success(isEditing ? "Provider updated" : "Provider added")
      onOpenChange(false)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not save provider")
    }
  }

  const providerChoices = PROVIDERS_BY_KIND[form.kind] ?? []

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{isEditing ? "Edit provider" : "Add provider"}</DialogTitle>
          <DialogDescription>
            {isEditing
              ? "Kind can't be changed after creation - add a new provider instead."
              : "Register a new model this platform can use for LLM/embedding/reranker calls."}
          </DialogDescription>
        </DialogHeader>

        <form onSubmit={(e) => void handleSubmit(e)} className="flex flex-col gap-3">
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="kind">Kind</Label>
            <Select
              items={[
                { label: "LLM", value: "llm" },
                { label: "Embedding", value: "embedding" },
                { label: "Reranker", value: "reranker" },
              ]}
              value={form.kind}
              onValueChange={(v) => {
                if (typeof v !== "string") return
                field("kind", v)
                field("provider", PROVIDERS_BY_KIND[v]?.[0] ?? "")
              }}
            >
              <SelectTrigger id="kind" disabled={isEditing}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="llm">LLM</SelectItem>
                <SelectItem value="embedding">Embedding</SelectItem>
                <SelectItem value="reranker">Reranker</SelectItem>
              </SelectContent>
            </Select>
          </div>

          <div className="flex flex-col gap-1.5">
            <Label htmlFor="provider">Provider</Label>
            <Select
              items={providerChoices.map((p) => ({ label: p, value: p }))}
              value={form.provider}
              onValueChange={(v) => typeof v === "string" && field("provider", v)}
            >
              <SelectTrigger id="provider">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {providerChoices.map((p) => (
                  <SelectItem key={p} value={p}>
                    {p}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="flex flex-col gap-1.5">
            <Label htmlFor="model_name">Model name</Label>
            <Input
              id="model_name"
              value={form.model_name}
              onChange={(e) => field("model_name", e.target.value)}
              placeholder="e.g. qwen3-vl:8b"
              required
            />
          </div>

          <div className="flex flex-col gap-1.5">
            <Label htmlFor="display_name">Display name</Label>
            <Input
              id="display_name"
              value={form.display_name}
              onChange={(e) => field("display_name", e.target.value)}
              placeholder="Optional - shown instead of provider/model"
            />
          </div>

          <div className="flex flex-col gap-1.5">
            <Label htmlFor="base_url">Host URL</Label>
            <Input
              id="base_url"
              value={form.base_url}
              onChange={(e) => field("base_url", e.target.value)}
              placeholder="Optional - defaults to this deployment's configured host"
            />
          </div>

          {form.kind === "llm" && form.provider !== "ollama" ? (
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="secret_env_var">API key env var</Label>
              <Input
                id="secret_env_var"
                value={form.secret_env_var}
                onChange={(e) => field("secret_env_var", e.target.value)}
                placeholder="e.g. GROK_API_KEY - names an env var, never the key itself"
              />
            </div>
          ) : null}

          <div className="mt-2 flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isPending}>
              Cancel
            </Button>
            <Button type="submit" disabled={isPending}>
              {isPending ? "Saving..." : isEditing ? "Save changes" : "Add provider"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  )
}
