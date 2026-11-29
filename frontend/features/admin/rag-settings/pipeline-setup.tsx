"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { type ModelProvider, useModelProviders, useUpdateRagSettings } from "@/features/admin/api"
import { providerLabel } from "@/features/admin/rag-settings/draft"
import { ProvidersTab } from "@/features/admin/rag-settings/providers-tab"
import { SettingField } from "@/features/admin/rag-settings/setting-field"

/** Shown until the first pipeline exists: nothing is preseeded, so an admin
 * adds providers here and picks the ones to start with. */
export function PipelineSetup() {
  const { data: llmProviders = [] } = useModelProviders("llm")
  const { data: embeddingProviders = [] } = useModelProviders("embedding")
  const { data: rerankerProviders = [] } = useModelProviders("reranker")
  const updateSettings = useUpdateRagSettings()

  const [llmId, setLlmId] = useState<string | null>(null)
  const [embeddingId, setEmbeddingId] = useState<string | null>(null)
  const [rerankerId, setRerankerId] = useState<string | null>(null)

  async function createPipeline() {
    if (!llmId || !embeddingId) return
    try {
      await updateSettings.mutateAsync({
        llm_provider_id: llmId,
        embedding_provider_id: embeddingId,
        ...(rerankerId ? { reranker_provider_id: rerankerId } : {}),
      })
      toast.success("AI Pipeline created - chat and uploads are ready to use.")
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not create the pipeline")
    }
  }

  return (
    <div className="flex flex-col gap-6">
      <Card>
        <CardHeader>
          <CardTitle>Set up the pipeline</CardTitle>
        </CardHeader>
        <CardContent>
          <p className="text-sm text-muted-foreground">
            Chat and document uploads are unavailable until this is done. Add your providers below, then
            choose an LLM and an embedding model.
          </p>
          <ProviderPicker id="setup_llm" label="LLM" providers={llmProviders} value={llmId} onChange={setLlmId} />
          <ProviderPicker
            id="setup_embedding"
            label="Embedding model"
            providers={embeddingProviders}
            value={embeddingId}
            onChange={setEmbeddingId}
          />
          <ProviderPicker
            id="setup_reranker"
            label="Reranker (optional)"
            providers={rerankerProviders}
            value={rerankerId}
            onChange={setRerankerId}
          />
          <div className="flex justify-end">
            <Button
              onClick={() => void createPipeline()}
              disabled={!llmId || !embeddingId}
              loading={updateSettings.isPending}
              loadingText="Creating..."
            >
              Create pipeline
            </Button>
          </div>
        </CardContent>
      </Card>

      <ProvidersTab />
    </div>
  )
}

function ProviderPicker({
  id,
  label,
  providers,
  value,
  onChange,
}: {
  id: string
  label: string
  providers: ModelProvider[]
  value: string | null
  onChange: (providerId: string) => void
}) {
  return (
    <SettingField label={label} htmlFor={id}>
      <Select
        items={providers.map((provider) => ({ label: providerLabel(provider), value: provider.id }))}
        value={value}
        onValueChange={(v) => typeof v === "string" && onChange(v)}
      >
        <SelectTrigger id={id} disabled={providers.length === 0}>
          <SelectValue placeholder={providers.length === 0 ? "Add a provider first" : "Select a model"} />
        </SelectTrigger>
        <SelectContent>
          {providers.map((provider) => (
            <SelectItem key={provider.id} value={provider.id}>
              {providerLabel(provider)}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </SettingField>
  )
}
