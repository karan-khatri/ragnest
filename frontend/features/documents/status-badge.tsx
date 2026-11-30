import { AlertTriangle, CheckCircle2, Clock, Loader2, Upload, XCircle } from "lucide-react"

import { Badge } from "@/components/ui/badge"

const STATUS_CONFIG = {
  pending: { label: "Pending", variant: "secondary" as const, icon: Clock },
  awaiting_parse: { label: "Needs parsed file", variant: "warning" as const, icon: Upload },
  processing: { label: "Processing", variant: "info" as const, icon: Loader2, spin: true },
  completed: { label: "Completed", variant: "success" as const, icon: CheckCircle2 },
  rejected: { label: "Rejected", variant: "destructive" as const, icon: XCircle },
  failed: { label: "Failed", variant: "destructive" as const, icon: AlertTriangle },
}

export function DocumentStatusBadge({ status }: { status: string }) {
  const config = STATUS_CONFIG[status as keyof typeof STATUS_CONFIG] ?? {
    label: status,
    variant: "outline" as const,
    icon: Clock,
  }
  const Icon = config.icon

  return (
    <Badge variant={config.variant}>
      <Icon className={"spin" in config && config.spin ? "animate-spin" : undefined} />
      {config.label}
    </Badge>
  )
}
