"use client"

import { useState } from "react"
import { toast } from "sonner"

import { AccessDenied } from "@/components/ui/access-denied"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { QueryError } from "@/components/ui/query-error"
import { Skeleton } from "@/components/ui/skeleton"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { TooltipProvider } from "@/components/ui/tooltip"
import { useModelProviders, useRagSettings, useUpdateRagSettings } from "@/features/admin/api"
import { GeneralTab } from "@/features/admin/rag-settings/general-tab"
import { IndexingTab } from "@/features/admin/rag-settings/indexing-tab"
import { INDEX_AFFECTING_FIELDS, type Draft } from "@/features/admin/rag-settings/draft"
import { PipelineSetup } from "@/features/admin/rag-settings/pipeline-setup"
import { ProvidersTab } from "@/features/admin/rag-settings/providers-tab"
import { RetrievalTab } from "@/features/admin/rag-settings/retrieval-tab"
import { useAuthStore } from "@/features/auth/store"

export default function RagSettingsPage() {
  const currentUser = useAuthStore((state) => state.user)
  const { data: settings, isLoading, error } = useRagSettings()
  // activeOnly: false - a provider that's currently configured on the
  // active pipeline but has since been deactivated must still appear here,
  // or its Select's value wouldn't match any option and would render blank,
  // making it look like nothing is configured when something actually is.
  // Each tab labels inactive entries explicitly so admins don't pick a
  // retired one by mistake going forward.
  const { data: llmProviders = [] } = useModelProviders("llm", { activeOnly: false })
  const { data: embeddingProviders = [] } = useModelProviders("embedding", { activeOnly: false })
  const { data: rerankerProviders = [] } = useModelProviders("reranker", { activeOnly: false })
  const updateSettings = useUpdateRagSettings()

  const [draft, setDraft] = useState<Draft>({})

  if (currentUser && !currentUser.permissions.includes("platform.rag_settings.manage")) {
    return <AccessDenied />
  }

  function setField<K extends keyof Draft>(key: K, value: Draft[K]) {
    setDraft((prev) => ({ ...prev, [key]: value }))
  }

  const isDirty = Object.keys(draft).length > 0
  const indexFieldsChanged = Object.keys(draft).filter((key) =>
    INDEX_AFFECTING_FIELDS.has(key as keyof Draft),
  )

  async function save() {
    try {
      const updated = await updateSettings.mutateAsync(draft)
      setDraft({})
      toast.success("AI Pipeline settings updated - takes effect immediately, no restart needed.")
      if (updated.warning) toast.warning(updated.warning)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not save changes")
    }
  }

  return (
    <TooltipProvider>
      <div className="mx-auto flex w-full max-w-5xl flex-col gap-6 px-6 py-8 pb-24">
        <div>
          <h1 className="mb-1 text-lg font-semibold tracking-tight text-foreground">AI Pipeline</h1>
          <p className="text-sm text-muted-foreground">
            Configure the retrieval and generation pipeline every conversation runs against. Changes
            apply immediately - editing a setting versions the pipeline rather than mutating it in
            place, so nothing here is destructive.
          </p>
        </div>

        {error ? (
          <QueryError error={error} fallback="Could not load AI Pipeline settings." />
        ) : isLoading || settings === undefined ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : settings === null ? (
          <PipelineSetup />
        ) : (
          <>
            <p className="text-xs text-muted-foreground">
              Active pipeline: <span className="font-medium text-foreground">{settings.pipeline_name}</span>{" "}
              (v{settings.pipeline_version}) - last updated {new Date(settings.updated_at).toLocaleString()}
              {settings.updated_by ? ` by user ${settings.updated_by}` : ""}
            </p>

            <Tabs defaultValue="general">
              <TabsList>
                <TabsTrigger value="general">General</TabsTrigger>
                <TabsTrigger value="retrieval">Retrieval</TabsTrigger>
                <TabsTrigger value="indexing">Indexing</TabsTrigger>
                <TabsTrigger value="providers">Providers</TabsTrigger>
                <TabsTrigger value="monitoring">Monitoring</TabsTrigger>
                <TabsTrigger value="evaluation">Evaluation</TabsTrigger>
              </TabsList>

              <TabsContent value="general">
                <GeneralTab settings={settings} draft={draft} setField={setField} llmProviders={llmProviders} />
              </TabsContent>

              <TabsContent value="retrieval">
                <RetrievalTab
                  settings={settings}
                  draft={draft}
                  setField={setField}
                  rerankerProviders={rerankerProviders}
                />
              </TabsContent>

              <TabsContent value="indexing">
                <IndexingTab
                  settings={settings}
                  draft={draft}
                  setField={setField}
                  embeddingProviders={embeddingProviders}
                />
              </TabsContent>

              <TabsContent value="providers">
                <ProvidersTab />
              </TabsContent>

              <TabsContent value="monitoring">
                <ComingSoon
                  title="Monitoring"
                  description="Latency, token usage, and retrieval-quality dashboards for this pipeline are planned but not built yet."
                />
              </TabsContent>

              <TabsContent value="evaluation">
                <ComingSoon
                  title="Evaluation"
                  description="Running eval sets against pipeline versions and comparing results is planned but not built yet."
                />
              </TabsContent>
            </Tabs>
          </>
        )}
      </div>

      {isDirty ? (
        <div className="fixed inset-x-0 bottom-0 z-40 border-t border-border bg-background/95 backdrop-blur-sm">
          <div className="mx-auto flex w-full max-w-5xl items-center justify-between gap-4 px-6 py-3">
            <p className="text-sm text-muted-foreground">
              {Object.keys(draft).length} unsaved change{Object.keys(draft).length === 1 ? "" : "s"}
              {indexFieldsChanged.length > 0 ? " - includes indexing settings" : ""}
            </p>
            <div className="flex items-center gap-2">
              <Button variant="outline" onClick={() => setDraft({})} disabled={updateSettings.isPending}>
                Discard
              </Button>
              {indexFieldsChanged.length > 0 ? (
                <ConfirmDialog
                  trigger={<Button disabled={updateSettings.isPending}>Save changes</Button>}
                  title="Save indexing changes?"
                  description="This changes how future documents are indexed. Existing documents keep their current chunks/embeddings until you rebuild the index on the Indexing tab."
                  confirmLabel="Save changes"
                  confirmVariant="default"
                  onConfirm={save}
                />
              ) : (
                <Button onClick={() => void save()} loading={updateSettings.isPending} loadingText="Saving...">
                  Save changes
                </Button>
              )}
            </div>
          </div>
        </div>
      ) : null}
    </TooltipProvider>
  )
}

function ComingSoon({ title, description }: { title: string; description: string }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-border px-6 py-12 text-center">
      <p className="text-sm font-medium text-foreground">{title}</p>
      <p className="max-w-sm text-sm text-muted-foreground">{description}</p>
    </div>
  )
}
