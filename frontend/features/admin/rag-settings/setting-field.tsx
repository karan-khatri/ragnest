"use client"

import { Info } from "lucide-react"

import { Label } from "@/components/ui/label"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { cn } from "@/lib/utils"

interface SettingFieldProps {
  label: string
  description?: string
  htmlFor?: string
  /** Renders a small "changed" dot next to the label - draft state that
   * hasn't been saved yet. */
  dirty?: boolean
  className?: string
  /** The control, rendered below the label (sliders/selects/inputs). Omit
   * when using `trailing` instead (switches). */
  children?: React.ReactNode
  /** The control, rendered to the right of the label on the same row
   * (switches) instead of below it. */
  trailing?: React.ReactNode
}

/**
 * Shared label + inline help-tooltip + control wrapper used by every field
 * across the AI Pipeline tabs, so hover-hint behavior and dirty-state
 * styling stay consistent instead of being re-implemented per field.
 */
export function SettingField({
  label,
  description,
  htmlFor,
  dirty,
  className,
  children,
  trailing,
}: SettingFieldProps) {
  const labelRow = (
    <div className="flex items-center gap-1.5">
      <Label htmlFor={htmlFor}>
        {label}
        {dirty ? (
          <span
            className="size-1.5 rounded-full bg-primary"
            aria-label="Unsaved change"
            title="Unsaved change"
          />
        ) : null}
      </Label>
      {description ? (
        <Tooltip>
          <TooltipTrigger
            className="text-muted-foreground hover:text-foreground"
            aria-label={`About ${label}`}
          >
            <Info className="size-3.5" />
          </TooltipTrigger>
          <TooltipContent>{description}</TooltipContent>
        </Tooltip>
      ) : null}
    </div>
  )

  if (trailing) {
    return (
      <div className={cn("flex items-center justify-between gap-4", className)}>
        {labelRow}
        {trailing}
      </div>
    )
  }

  return (
    <div className={cn("flex flex-col gap-1.5", className)}>
      {labelRow}
      {children}
    </div>
  )
}
