"use client"

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import type { ModelProvider, RagSettings } from "@/features/admin/api"
import { type Draft, providerLabel, type SetField } from "@/features/admin/rag-settings/draft"
import { PromptEditor } from "@/features/admin/rag-settings/prompt-editor"
import { SettingField } from "@/features/admin/rag-settings/setting-field"

interface RetrievalTabProps {
  settings: RagSettings
  draft: Draft
  setField: SetField
  rerankerProviders: ModelProvider[]
}

const NO_RERANKER = "__none__"

export function RetrievalTab({ settings, draft, setField, rerankerProviders }: RetrievalTabProps) {
  const searchType = draft.search_type ?? settings.search_type
  const topK = draft.top_k ?? settings.rag_top_k
  const similarityThreshold = draft.similarity_threshold ?? settings.rag_similarity_threshold
  const rerankerProviderId =
    draft.reranker_provider_id !== undefined ? draft.reranker_provider_id : settings.reranker_provider_id
  const enableQueryRewrite = draft.enable_query_rewrite ?? settings.enable_query_rewrite
  const rewritePromptId =
    draft.rewrite_prompt_id !== undefined ? draft.rewrite_prompt_id : settings.rewrite_prompt_id
  const enableContextCompression = draft.enable_context_compression ?? settings.enable_context_compression
  const compressionPromptId =
    draft.compression_prompt_id !== undefined ? draft.compression_prompt_id : settings.compression_prompt_id
  const enableMultiQuery = draft.enable_multi_query ?? settings.enable_multi_query
  const multiQueryCount = draft.multi_query_count ?? settings.multi_query_count
  const candidatePoolSize = draft.candidate_pool_size ?? settings.rag_candidate_pool_size
  const hybridAlpha = draft.hybrid_alpha ?? settings.hybrid_alpha

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle>Search strategy</CardTitle>
        </CardHeader>
        <CardContent>
          <SettingField
            label="Search type"
            description="'Auto' picks dense/BM25/hybrid per-query based on intent classification - the same behavior as before this setting existed. Manual overrides always use the chosen strategy."
            htmlFor="search_type"
            dirty={draft.search_type !== undefined}
          >
            <Select
              items={[
                { label: "Auto", value: "auto" },
                { label: "Dense (vector only)", value: "dense" },
                { label: "BM25 (keyword only)", value: "bm25" },
                { label: "Hybrid", value: "hybrid" },
              ]}
              value={searchType}
              onValueChange={(v) => typeof v === "string" && setField("search_type", v)}
            >
              <SelectTrigger id="search_type">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="auto">Auto</SelectItem>
                <SelectItem value="dense">Dense (vector only)</SelectItem>
                <SelectItem value="bm25">BM25 (keyword only)</SelectItem>
                <SelectItem value="hybrid">Hybrid</SelectItem>
              </SelectContent>
            </Select>
          </SettingField>

          <SettingField
            label={`Results returned: ${topK}`}
            description="How many chunks are passed to the LLM as context after retrieval and reranking."
            dirty={draft.top_k !== undefined}
          >
            <Slider
              value={topK}
              onValueChange={(v) => typeof v === "number" && setField("top_k", v)}
              min={1}
              max={50}
              step={1}
              thumbLabel="Results returned"
            />
          </SettingField>

          <SettingField
            label={`Similarity threshold: ${similarityThreshold.toFixed(2)}`}
            description="Chunks scoring below this similarity are discarded before reranking, regardless of top-K."
            dirty={draft.similarity_threshold !== undefined}
          >
            <Slider
              value={similarityThreshold}
              onValueChange={(v) => typeof v === "number" && setField("similarity_threshold", v)}
              min={0}
              max={1}
              step={0.05}
              thumbLabel="Similarity threshold"
            />
          </SettingField>

          <SettingField
            label="Reranker"
            description="Re-scores the candidate pool with a cross-encoder before truncating to the final result count. Disabling it is faster but usually lower quality."
            htmlFor="reranker_provider_id"
            dirty={draft.reranker_provider_id !== undefined}
          >
            <Select
              items={[
                { label: "None (skip reranking)", value: NO_RERANKER },
                ...rerankerProviders.map((provider) => ({ label: providerLabel(provider), value: provider.id })),
              ]}
              value={rerankerProviderId ?? NO_RERANKER}
              onValueChange={(v) =>
                typeof v === "string" && setField("reranker_provider_id", v === NO_RERANKER ? null : v)
              }
            >
              <SelectTrigger id="reranker_provider_id">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={NO_RERANKER}>None (skip reranking)</SelectItem>
                {rerankerProviders.map((provider) => (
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
          <CardTitle>Query processing</CardTitle>
        </CardHeader>
        <CardContent>
          <SettingField
            label="Query rewriting"
            description="Rewrites conversational follow-ups into standalone search queries before retrieval. Intent classification still always runs - only the rewritten query text is skipped when disabled."
            htmlFor="enable_query_rewrite"
            trailing={
              <Switch
                id="enable_query_rewrite"
                checked={enableQueryRewrite}
                onCheckedChange={(v) => setField("enable_query_rewrite", v)}
              />
            }
          />
          {enableQueryRewrite ? (
            <PromptEditor
              role="rewrite"
              label="Query Rewrite Prompt"
              activeTemplateId={rewritePromptId}
              activeContent={settings.rewrite_prompt}
              onActivate={(id) => setField("rewrite_prompt_id", id)}
            />
          ) : null}

          <SettingField
            label="Context compression"
            description="Summarizes/trims retrieved chunks before they're sent to the LLM, reducing token usage on long contexts."
            htmlFor="enable_context_compression"
            trailing={
              <Switch
                id="enable_context_compression"
                checked={enableContextCompression}
                onCheckedChange={(v) => setField("enable_context_compression", v)}
              />
            }
          />
          {enableContextCompression ? (
            <PromptEditor
              role="compression"
              label="Context Compression Prompt"
              activeTemplateId={compressionPromptId}
              activeContent={settings.compression_prompt}
              onActivate={(id) => setField("compression_prompt_id", id)}
            />
          ) : null}

          <SettingField
            label="Multi-query retrieval"
            description="Generates several phrasings of the query and fuses their results (bounded, one extra LLM call). Increases recall at the cost of latency."
            htmlFor="enable_multi_query"
            trailing={
              <Switch
                id="enable_multi_query"
                checked={enableMultiQuery}
                onCheckedChange={(v) => setField("enable_multi_query", v)}
              />
            }
          />
          {enableMultiQuery ? (
            <SettingField
              label={`Query variants: ${multiQueryCount}`}
              description="How many rephrased variants of the query to generate and search, in addition to the original."
              dirty={draft.multi_query_count !== undefined}
            >
              <Slider
                value={multiQueryCount}
                onValueChange={(v) => typeof v === "number" && setField("multi_query_count", v)}
                min={2}
                max={5}
                step={1}
                thumbLabel="Query variants"
              />
            </SettingField>
          ) : null}
        </CardContent>
      </Card>

      <Card>
        <Collapsible>
          <CardHeader>
            <CollapsibleTrigger>
              <CardTitle>Advanced</CardTitle>
            </CollapsibleTrigger>
          </CardHeader>
          <CollapsibleContent>
            <CardContent>
              <SettingField
                label={`Candidate pool size: ${candidatePoolSize}`}
                description="How many chunks are fetched before reranking narrows them down to the final top-K. Must be at least top-K."
                dirty={draft.candidate_pool_size !== undefined}
              >
                <Slider
                  value={candidatePoolSize}
                  onValueChange={(v) => typeof v === "number" && setField("candidate_pool_size", v)}
                  min={topK}
                  max={200}
                  step={1}
                  thumbLabel="Candidate pool size"
                />
              </SettingField>

              <SettingField
                label={`Hybrid alpha: ${hybridAlpha.toFixed(2)}`}
                description="Only used in hybrid search mode - weights dense-vector score (1.0) vs. BM25 keyword score (0.0) during fusion."
                dirty={draft.hybrid_alpha !== undefined}
              >
                <Slider
                  value={hybridAlpha}
                  onValueChange={(v) => typeof v === "number" && setField("hybrid_alpha", v)}
                  min={0}
                  max={1}
                  step={0.05}
                  thumbLabel="Hybrid alpha"
                />
              </SettingField>
            </CardContent>
          </CollapsibleContent>
        </Collapsible>
      </Card>
    </div>
  )
}
