import { DocumentList } from "@/features/documents/document-list"
import { UploadDialog } from "@/features/documents/upload-dialog"

export default function DocumentsPage() {
  return (
    <div className="flex h-full flex-col">
      <header className="flex items-center justify-between border-b border-border px-6 py-4">
        <h1 className="text-lg font-semibold tracking-tight text-foreground">Documents</h1>
        <UploadDialog />
      </header>
      <div className="flex-1 overflow-y-auto">
        <DocumentList />
      </div>
    </div>
  )
}
