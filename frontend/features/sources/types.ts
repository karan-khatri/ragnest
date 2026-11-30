/** Where in a document an answer's source points. A new object each time one is
 * chosen, so choosing the same source again goes back to it. */
export interface SourceTarget {
  documentId: string
  fileName: string
  /** Position in the PDF, from 1. */
  page: number
  /** The page number printed on that page, when it differs. */
  pageLabel: string | null
  section: string | null
  /** The retrieved text to mark on the page. */
  passages: string[]
}
