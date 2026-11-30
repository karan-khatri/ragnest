"use client"

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import type { ModelProvider, RagSettings } from "@/features/admin/api"
import { type Draft, providerLabel, type SetField } from "@/features/admin/rag-settings/draft"
import { RebuildIndexBanner } from "@/features/admin/rag-settings/rebuild-index-banner"
import { SettingField } from "@/features/admin/rag-settings/setting-field"

interface IndexingTabProps {
  settings: RagSettings
  draft: Draft
  setField: SetField
  embeddingProviders: ModelProvider[]
}

export function IndexingTab({ settings, draft, setField, embeddingProviders }: IndexingTabProps) {
  const chunkingStrategy = draft.chunking_strategy ?? settings.chunking_strategy
  const chunkSize = draft.chunk_size ?? settings.chunk_size
  const chunkOverlap = draft.chunk_overlap ?? settings.chunk_overlap
  const semanticSimilarityThreshold = draft.semantic_similarity_threshold ?? settings.semantic_similarity_threshold
  const embeddingProviderId = draft.embedding_provider_id ?? settings.embedding_provider_id

  return (
    <div className="flex flex-col gap-4">
      <Card className="border-amber-500/30 bg-amber-500/5">
        <CardContent>
          <CardDescription className="text-amber-700 dark:text-amber-400">
            Changes on this tab only affect newly-ingested documents. Existing documents keep the
            embeddings/chunks they were indexed with until you rebuild the index below. The chunking
            settings apply to standard documents only: Docling documents are always chunked by their
            structure.
          </CardDescription>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Chunking</CardTitle>
        </CardHeader>
        <CardContent>
          <SettingField
            label="Chunking strategy"
            description="'Char' splits by fixed character count. 'Semantic' splits at natural topic boundaries using embedding similarity - slower to index, often better retrieval quality."
            htmlFor="chunking_strategy"
            dirty={draft.chunking_strategy !== undefined}
          >
            <Select
              items={[
                { label: "Character-based", value: "char" },
                { label: "Semantic", value: "semantic" },
              ]}
              value={chunkingStrategy}
              onValueChange={(v) => typeof v === "string" && setField("chunking_strategy", v)}
            >
              <SelectTrigger id="chunking_strategy">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="char">Character-based</SelectItem>
                <SelectItem value="semantic">Semantic</SelectItem>
              </SelectContent>
            </Select>
          </SettingField>

          <SettingField
            label={`Chunk size: ${chunkSize} characters`}
            description="Target size of each chunk before it's embedded and stored."
            dirty={draft.chunk_size !== undefined}
          >
            <Slider
              value={chunkSize}
              onValueChange={(v) => typeof v === "number" && setField("chunk_size", v)}
              min={100}
              max={8000}
              step={50}
              thumbLabel="Chunk size"
            />
          </SettingField>

          <SettingField
            label={`Chunk overlap: ${chunkOverlap} characters`}
            description="How much consecutive chunks overlap, so context near a chunk boundary isn't lost. Must be smaller than chunk size."
            dirty={draft.chunk_overlap !== undefined}
          >
            <Slider
              value={chunkOverlap}
              onValueChange={(v) => typeof v === "number" && setField("chunk_overlap", v)}
              min={0}
              max={Math.max(chunkSize - 1, 1)}
              step={10}
              thumbLabel="Chunk overlap"
            />
          </SettingField>

          {chunkingStrategy === "semantic" ? (
            <SettingField
              label={`Semantic similarity threshold: ${semanticSimilarityThreshold.toFixed(2)}`}
              description="How similar consecutive sentences must be to stay in the same chunk when using semantic chunking."
              dirty={draft.semantic_similarity_threshold !== undefined}
            >
              <Slider
                value={semanticSimilarityThreshold}
                onValueChange={(v) => typeof v === "number" && setField("semantic_similarity_threshold", v)}
                min={0}
                max={1}
                step={0.05}
                thumbLabel="Semantic similarity threshold"
              />
            </SettingField>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Embeddings</CardTitle>
        </CardHeader>
        <CardContent>
          <SettingField
            label="Embedding provider"
            description="Which model converts chunks into vectors. Changing this makes existing vectors incomparable to new ones - requires a rebuild."
            htmlFor="embedding_provider_id"
            dirty={draft.embedding_provider_id !== undefined}
          >
            <Select
              items={embeddingProviders.map((provider) => ({
                label: providerLabel(provider),
                value: provider.id,
              }))}
              value={embeddingProviderId}
              onValueChange={(v) => typeof v === "string" && setField("embedding_provider_id", v)}
            >
              <SelectTrigger id="embedding_provider_id">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {embeddingProviders.map((provider) => (
                  <SelectItem key={provider.id} value={provider.id}>
                    {providerLabel(provider)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </SettingField>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Rebuild index</CardTitle>
        </CardHeader>
        <CardContent>
          <RebuildIndexBanner />
        </CardContent>
      </Card>
    </div>
  )
}
