"use client"

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import type { ModelProvider, RagSettings } from "@/features/admin/api"
import { type Draft, providerLabel, type SetField } from "@/features/admin/rag-settings/draft"
import { PromptEditor } from "@/features/admin/rag-settings/prompt-editor"
import { SettingField } from "@/features/admin/rag-settings/setting-field"

interface GeneralTabProps {
  settings: RagSettings
  draft: Draft
  setField: SetField
  llmProviders: ModelProvider[]
}

export function GeneralTab({ settings, draft, setField, llmProviders }: GeneralTabProps) {
  const temperature = draft.temperature ?? settings.llm_temperature
  const topP = draft.top_p ?? settings.llm_top_p
  const maxTokens = draft.max_tokens !== undefined ? draft.max_tokens : settings.llm_max_tokens
  const responseFormat = draft.response_format ?? settings.response_format
  const enableStreaming = draft.enable_streaming ?? settings.enable_streaming
  const enableCitations = draft.enable_citations ?? settings.enable_citations
  const llmProviderId = draft.llm_provider_id ?? settings.llm_provider_id
  const systemPromptId = draft.system_prompt_id !== undefined ? draft.system_prompt_id : settings.system_prompt_id

  return (
    <div className="flex flex-col gap-4">
      <Card>
        <CardHeader>
          <CardTitle>Language model</CardTitle>
        </CardHeader>
        <CardContent>
          <SettingField
            label="Provider & model"
            description="Which LLM generates chat responses. Adding a new vendor is a platform-level ModelProvider row, not a code change."
            htmlFor="llm_provider_id"
            dirty={draft.llm_provider_id !== undefined}
          >
            <Select
              items={llmProviders.map((provider) => ({ label: providerLabel(provider), value: provider.id }))}
              value={llmProviderId}
              onValueChange={(v) => typeof v === "string" && setField("llm_provider_id", v)}
            >
              <SelectTrigger id="llm_provider_id">
                <SelectValue placeholder="Select a provider" />
              </SelectTrigger>
              <SelectContent>
                {llmProviders.map((provider) => (
                  <SelectItem key={provider.id} value={provider.id}>
                    {providerLabel(provider)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </SettingField>

          <SettingField
            label={`Temperature: ${temperature.toFixed(2)}`}
            description="Higher values make responses more random/creative; lower values make them more focused and deterministic."
            dirty={draft.temperature !== undefined}
          >
            <Slider
              value={temperature}
              onValueChange={(v) => typeof v === "number" && setField("temperature", v)}
              min={0}
              max={2}
              step={0.05}
              thumbLabel="Temperature"
            />
          </SettingField>

          <SettingField
            label={`Top P: ${topP.toFixed(2)}`}
            description="Nucleus sampling cutoff - only tokens within this cumulative probability mass are considered."
            dirty={draft.top_p !== undefined}
          >
            <Slider
              value={topP}
              onValueChange={(v) => typeof v === "number" && setField("top_p", v)}
              min={0.05}
              max={1}
              step={0.05}
              thumbLabel="Top P"
            />
          </SettingField>

          <SettingField
            label="Max tokens"
            description="Caps how long a single response can be. Leave empty for the provider's own default limit."
            htmlFor="max_tokens"
            dirty={draft.max_tokens !== undefined}
          >
            <Input
              id="max_tokens"
              type="number"
              min={1}
              value={maxTokens ?? ""}
              placeholder="Unlimited"
              onChange={(e) => setField("max_tokens", e.target.value === "" ? null : Number(e.target.value))}
            />
          </SettingField>

          <SettingField
            label="Response format"
            description="Whether the assistant's replies are plain markdown or structured JSON."
            dirty={draft.response_format !== undefined}
          >
            <Select
              items={[
                { label: "Markdown", value: "markdown" },
                { label: "JSON", value: "json" },
              ]}
              value={responseFormat}
              onValueChange={(v) => typeof v === "string" && setField("response_format", v)}
            >
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="markdown">Markdown</SelectItem>
                <SelectItem value="json">JSON</SelectItem>
              </SelectContent>
            </Select>
          </SettingField>

          <SettingField
            label="Stream responses"
            description="Send tokens to the client as they're generated instead of waiting for the full response."
            htmlFor="enable_streaming"
            trailing={
              <Switch
                id="enable_streaming"
                checked={enableStreaming}
                onCheckedChange={(v) => setField("enable_streaming", v)}
              />
            }
          />

          <SettingField
            label="Show citations"
            description="Include source-chunk citations alongside generated answers. Always computed cheaply; this only controls whether they're sent to the client."
            htmlFor="enable_citations"
            trailing={
              <Switch
                id="enable_citations"
                checked={enableCitations}
                onCheckedChange={(v) => setField("enable_citations", v)}
              />
            }
          />
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>System prompt</CardTitle>
        </CardHeader>
        <CardContent>
          <PromptEditor
            role="system"
            label="System Prompt"
            activeTemplateId={systemPromptId}
            activeContent={settings.system_prompt}
            onActivate={(id) => setField("system_prompt_id", id)}
          />
        </CardContent>
      </Card>
    </div>
  )
}
