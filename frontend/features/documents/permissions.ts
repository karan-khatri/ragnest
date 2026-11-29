"use client"

import { useAuthStore } from "@/features/auth/store"
import { useWorkspaceMembers } from "@/features/workspaces/api"

import type { DocumentStatus } from "./api"

/** Mirrors the backend's rule for deleting a document or supplying its parsed
 * ZIP (api/v1/endpoints/pdfs.py): the uploader, or anyone holding
 * workspace.documents.delete. Members are fetched once per list, not per row. */
export function useCanManageDocument(workspaceId: string | null) {
  const currentUser = useAuthStore((state) => state.user)
  const { data: members } = useWorkspaceMembers(workspaceId)
  const canManageAny = (members?.find((m) => m.user_id === currentUser?.id)?.permissions ?? []).includes(
    "workspace.documents.delete",
  )

  return (document: DocumentStatus) => document.user_id === currentUser?.id || canManageAny
}
