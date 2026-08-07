import type { ModelProvider, UpdateRagSettings } from "@/features/admin/api"

/** Only the fields the admin has actually touched this session - mirrors
 * the backend's own "present means changed, absent means leave alone"
 * PATCH semantics (see UpdateRagSettings' docstring), so Save only ever
 * sends what was really edited. */
export type Draft = Partial<UpdateRagSettings>

export type SetField = <K extends keyof UpdateRagSettings>(key: K, value: UpdateRagSettings[K]) => void

/** Fields that require reindexing existing documents to take effect - kept
 * in sync with the backend's _INDEX_AFFECTING_FIELDS (api/v1/endpoints/admin.py). */
export const INDEX_AFFECTING_FIELDS = new Set<keyof UpdateRagSettings>([
  "chunking_strategy",
  "chunk_size",
  "chunk_overlap",
  "semantic_similarity_threshold",
  "embedding_provider_id",
])

/** Shared across every provider Select in these tabs - the provider lists
 * are fetched with activeOnly: false (see the page's fetch comment) so a
 * deactivated-but-still-configured provider doesn't vanish from its own
 * Select and render blank; this makes that state visible instead of silent. */
export function providerLabel(provider: ModelProvider): string {
  const base = provider.display_name ?? `${provider.provider} - ${provider.model_name}`
  return provider.is_active ? base : `${base} (inactive)`
}
