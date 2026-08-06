"use client"

import { useState } from "react"
import { Pencil, Plus, Trash2 } from "lucide-react"
import { toast } from "sonner"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import {
  Tabs,
  TabsList,
  TabsTrigger,
} from "@/components/ui/tabs"
import {
  type ModelProvider,
  useDeleteModelProvider,
  useModelProviders,
  useUpdateModelProvider,
} from "@/features/admin/api"
import { ProviderModal } from "@/features/admin/rag-settings/provider-modal"

const KIND_LABELS: Record<string, string> = {
  llm: "LLM",
  embedding: "Embedding",
  reranker: "Reranker",
}

export function ProvidersTab() {
  const [kindFilter, setKindFilter] = useState("all")
  const { data: providers, isLoading } = useModelProviders(
    kindFilter === "all" ? undefined : kindFilter,
    { activeOnly: false },
  )
  const updateProvider = useUpdateModelProvider()
  const deleteProvider = useDeleteModelProvider()

  const [modalOpen, setModalOpen] = useState(false)
  const [editingProvider, setEditingProvider] = useState<ModelProvider | null>(null)

  function openCreate() {
    setEditingProvider(null)
    setModalOpen(true)
  }

  function openEdit(provider: ModelProvider) {
    setEditingProvider(provider)
    setModalOpen(true)
  }

  async function toggleActive(provider: ModelProvider) {
    try {
      await updateProvider.mutateAsync({
        providerId: provider.id,
        changes: { is_active: !provider.is_active },
      })
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not update provider")
    }
  }

  async function handleDelete(provider: ModelProvider) {
    try {
      await deleteProvider.mutateAsync(provider.id)
      toast.success("Provider deleted")
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Could not delete provider")
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-4">
        <Tabs value={kindFilter} onValueChange={(v) => typeof v === "string" && setKindFilter(v)}>
          <TabsList>
            <TabsTrigger value="all">All</TabsTrigger>
            <TabsTrigger value="llm">LLM</TabsTrigger>
            <TabsTrigger value="embedding">Embedding</TabsTrigger>
            <TabsTrigger value="reranker">Reranker</TabsTrigger>
          </TabsList>
        </Tabs>
        <Button size="sm" onClick={openCreate}>
          <Plus className="size-3.5" aria-hidden="true" />
          Add provider
        </Button>
      </div>

      {isLoading ? (
        <div className="flex flex-col gap-2">
          <Skeleton className="h-10 w-full" />
          <Skeleton className="h-10 w-full" />
        </div>
      ) : !providers || providers.length === 0 ? (
        <p className="py-8 text-center text-sm text-muted-foreground">
          No providers yet - add one to get started.
        </p>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border bg-muted/40 text-left text-xs text-muted-foreground">
                <th className="px-3 py-2 font-medium">Kind</th>
                <th className="px-3 py-2 font-medium">Provider</th>
                <th className="px-3 py-2 font-medium">Model</th>
                <th className="px-3 py-2 font-medium">Host URL</th>
                <th className="px-3 py-2 font-medium">Status</th>
                <th className="px-3 py-2 font-medium text-right">Actions</th>
              </tr>
            </thead>
            <tbody>
              {providers.map((provider) => (
                <tr key={provider.id} className="border-b border-border last:border-0">
                  <td className="px-3 py-2">
                    <Badge variant="outline">{KIND_LABELS[provider.kind] ?? provider.kind}</Badge>
                  </td>
                  <td className="px-3 py-2">{provider.provider}</td>
                  <td className="px-3 py-2">
                    <div className="font-medium text-foreground">{provider.display_name ?? provider.model_name}</div>
                    {provider.display_name ? (
                      <div className="text-xs text-muted-foreground">{provider.model_name}</div>
                    ) : null}
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">{provider.base_url ?? "—"}</td>
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-2">
                      <Switch
                        checked={provider.is_active}
                        onCheckedChange={() => void toggleActive(provider)}
                        aria-label={provider.is_active ? "Deactivate" : "Activate"}
                      />
                      <span className="text-xs text-muted-foreground">
                        {provider.is_active ? "Active" : "Inactive"}
                      </span>
                    </div>
                  </td>
                  <td className="px-3 py-2">
                    <div className="flex items-center justify-end gap-1">
                      <Button variant="ghost" size="icon-sm" onClick={() => openEdit(provider)} aria-label="Edit">
                        <Pencil className="size-3.5" />
                      </Button>
                      <ConfirmDialog
                        trigger={
                          <Button variant="ghost" size="icon-sm" aria-label="Delete">
                            <Trash2 className="size-3.5" />
                          </Button>
                        }
                        title="Delete this provider?"
                        description="Only possible if it's never been used by a pipeline configuration. If it's in use, deactivate it instead."
                        confirmLabel="Delete"
                        onConfirm={() => handleDelete(provider)}
                      />
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <ProviderModal
        open={modalOpen}
        onOpenChange={setModalOpen}
        provider={editingProvider}
        defaultKind={kindFilter === "all" ? "llm" : kindFilter}
      />
    </div>
  )
}
