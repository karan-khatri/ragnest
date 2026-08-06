import type { UpdateRagSettings } from "@/features/admin/api"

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
