import { useQuery } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type DocumentFile = components["schemas"]["DocumentFile"]

export function useDocumentFile(documentId: string) {
  return useQuery({
    queryKey: ["document-file", documentId],
    queryFn: async (): Promise<DocumentFile> => {
      const response = await api.GET("/api/v1/pdfs/{document_id}/file", {
        params: { path: { document_id: documentId } },
      })
      return unwrap(response, "Could not open this document")
    },
    // Each link is signed anew: refetching under an open reader would reload
    // the file, while a link kept for later may have expired.
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  })
}
