"use client"

import { useEffect, useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import { type UpdateRagSettings, useRagSettings, useUpdateRagSettings } from "@/features/admin/api"
import { useAuthStore } from "@/features/auth/store"

const selectClassName =
  "h-8 w-full rounded-lg border border-input bg-transparent px-2.5 text-sm outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"

export default function RagSettingsPage() {
  const currentUser = useAuthStore((state) => state.user)
  const { data: settings, isLoading, error } = useRagSettings()
  const updateSettings = useUpdateRagSettings()

  const [form, setForm] = useState<UpdateRagSettings | null>(null)

  useEffect(() => {
    if (settings) {
      setForm({
        llm_provider: settings.llm_provider,
        llm_model: settings.llm_model,
        chunking_strategy: settings.chunking_strategy,
        embedding_provider: settings.embedding_provider,
        ollama_embedding_model: settings.ollama_embedding_model,
        st_embedding_model: settings.st_embedding_model,
        reranker_provider: settings.reranker_provider,
        rag_reranker_model: settings.rag_reranker_model,
      })
    }
  }, [settings])

  if (currentUser && !currentUser.permissions.includes("platform.rag_settings.manage")) {
    return (
      <div className="mx-auto w-full max-w-2xl px-6 py-8">
        <p className="text-sm text-muted-foreground">
          You don&apos;t have access to this page.
        </p>
      </div>
    )
  }

  function field<K extends keyof UpdateRagSettings>(key: K, value: UpdateRagSettings[K]) {
    setForm((prev) => (prev ? { ...prev, [key]: value } : prev))
  }

  function handleSave() {
    if (!form) return
    updateSettings.mutate(form, {
      onSuccess: (updated) => {
        toast.success("RAG settings updated - takes effect immediately, no restart needed.")
        if (updated.warning) toast.warning(updated.warning)
      },
      onError: (err) => toast.error(err instanceof Error ? err.message : "Update failed"),
    })
  }

  return (
    <div className="mx-auto w-full max-w-2xl px-6 py-8">
      <h1 className="mb-1 text-lg font-semibold tracking-tight text-foreground">RAG Settings</h1>
      <p className="mb-6 text-sm text-muted-foreground">
        Change the active LLM, chunking strategy, embedding model, and reranker at runtime - takes
        effect on the next request, no restart required. Only visible to admins.
      </p>

      {isLoading || !form ? (
        <div className="flex flex-col gap-2">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : error ? (
        <p className="text-sm text-destructive">
          {error instanceof Error ? error.message : "Could not load RAG settings."}
        </p>
      ) : (
        <div className="flex flex-col gap-6 rounded-xl border border-border p-5">
          <section className="flex flex-col gap-3">
            <h2 className="text-sm font-semibold text-foreground">Chat LLM</h2>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="llm_provider">Provider</Label>
              <select
                id="llm_provider"
                className={selectClassName}
                value={form.llm_provider ?? ""}
                onChange={(e) => field("llm_provider", e.target.value)}
              >
                <option value="ollama">ollama</option>
                <option value="grok">grok</option>
              </select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="llm_model">Model</Label>
              <Input
                id="llm_model"
                value={form.llm_model ?? ""}
                onChange={(e) => field("llm_model", e.target.value)}
              />
            </div>
          </section>

          <section className="flex flex-col gap-3 border-t border-border/60 pt-4">
            <h2 className="text-sm font-semibold text-foreground">Chunking</h2>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="chunking_strategy">Strategy</Label>
              <select
                id="chunking_strategy"
                className={selectClassName}
                value={form.chunking_strategy ?? ""}
                onChange={(e) => field("chunking_strategy", e.target.value)}
              >
                <option value="char">char</option>
                <option value="semantic">semantic</option>
              </select>
            </div>
          </section>

          <section className="flex flex-col gap-3 border-t border-border/60 pt-4">
            <h2 className="text-sm font-semibold text-foreground">Embeddings</h2>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="embedding_provider">Provider</Label>
              <select
                id="embedding_provider"
                className={selectClassName}
                value={form.embedding_provider ?? ""}
                onChange={(e) => field("embedding_provider", e.target.value)}
              >
                <option value="ollama">ollama</option>
                <option value="sentence_transformers">sentence_transformers</option>
              </select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="ollama_embedding_model">Ollama embedding model</Label>
              <Input
                id="ollama_embedding_model"
                value={form.ollama_embedding_model ?? ""}
                onChange={(e) => field("ollama_embedding_model", e.target.value)}
              />
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="st_embedding_model">sentence-transformers model</Label>
              <Input
                id="st_embedding_model"
                value={form.st_embedding_model ?? ""}
                onChange={(e) => field("st_embedding_model", e.target.value)}
              />
            </div>
            <p className="text-xs text-muted-foreground">
              Changing the embedding provider means existing documents won&apos;t match new
              queries until re-ingested - vectors from a different model aren&apos;t comparable.
            </p>
          </section>

          <section className="flex flex-col gap-3 border-t border-border/60 pt-4">
            <h2 className="text-sm font-semibold text-foreground">Reranker</h2>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="reranker_provider">Provider</Label>
              <select
                id="reranker_provider"
                className={selectClassName}
                value={form.reranker_provider ?? ""}
                onChange={(e) => field("reranker_provider", e.target.value)}
              >
                <option value="cross_encoder">cross_encoder</option>
                <option value="none">none (skip reranking)</option>
              </select>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="rag_reranker_model">Cross-encoder model</Label>
              <Input
                id="rag_reranker_model"
                value={form.rag_reranker_model ?? ""}
                onChange={(e) => field("rag_reranker_model", e.target.value)}
              />
            </div>
          </section>

          <div className="flex items-center justify-between border-t border-border/60 pt-4">
            <p className="text-xs text-muted-foreground">
              Last updated {new Date(settings!.updated_at).toLocaleString()}
              {settings!.updated_by ? ` by user ${settings!.updated_by}` : ""}
            </p>
            <Button onClick={handleSave} disabled={updateSettings.isPending}>
              {updateSettings.isPending ? "Saving..." : "Save changes"}
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
