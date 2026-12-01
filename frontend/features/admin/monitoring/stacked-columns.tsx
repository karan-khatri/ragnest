"use client"

import { useState } from "react"

import { axisTicks, formatCount } from "./format"

export interface Series {
  name: string
  /** A CSS colour, e.g. "var(--viz-1)". */
  color: string
}

export interface Column {
  /** Short, for the axis. */
  label: string
  /** In full, for the tooltip, the table and screen readers. */
  title: string
  values: number[] // one per series
}

const PLOT_HEIGHT = 144

/** Columns over time, stacked by series: hover or focus one for its numbers; the
 * table below holds every value. */
export function StackedColumns({
  title,
  series,
  columns,
  emptyMessage,
}: {
  readonly title: string
  readonly series: readonly Series[]
  readonly columns: readonly Column[]
  /** Shown instead of a blank grid when every value is zero. */
  readonly emptyMessage: string
}) {
  const [active, setActive] = useState<number | null>(null)
  const totals = columns.map((column) => column.values.reduce((sum, value) => sum + value, 0))
  const ticks = axisTicks(Math.max(...totals, 0))
  const top = ticks[ticks.length - 1]
  // About six labels along the axis, however many columns there are.
  const labelEvery = Math.max(Math.ceil(columns.length / 6), 1)
  const shown = active === null ? null : columns[active]

  if (totals.every((total) => total === 0)) {
    return (
      <figure className="flex h-full flex-col gap-3">
        <figcaption className="text-sm font-semibold text-foreground">{title}</figcaption>
        <p
          className="flex flex-1 items-center justify-center text-sm text-muted-foreground"
          style={{ minHeight: PLOT_HEIGHT }}
        >
          {emptyMessage}
        </p>
      </figure>
    )
  }

  return (
    <figure className="flex flex-col gap-3">
      <figcaption className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-sm font-semibold text-foreground">{title}</span>
        {series.length > 1 ? (
          <ul className="flex flex-wrap gap-3 text-xs text-muted-foreground">
            {series.map((item) => (
              <li key={item.name} className="flex items-center gap-1.5">
                <span aria-hidden="true" className="size-2.5 rounded-[3px]" style={{ background: item.color }} />
                {item.name}
              </li>
            ))}
          </ul>
        ) : null}
      </figcaption>

      <div className="flex gap-2">
        <div
          aria-hidden="true"
          className="relative w-10 shrink-0 text-[10px] tabular-nums text-muted-foreground"
          style={{ height: PLOT_HEIGHT }}
        >
          {ticks.map((tick) => (
            <span key={tick} className="absolute right-0 translate-y-1/2" style={{ bottom: `${(tick / top) * 100}%` }}>
              {formatCount(tick)}
            </span>
          ))}
        </div>

        <div className="relative min-w-0 flex-1">
          <div className="relative" style={{ height: PLOT_HEIGHT }} onPointerLeave={() => setActive(null)}>
            {ticks.map((tick) => (
              <span
                key={tick}
                aria-hidden="true"
                className="absolute inset-x-0 border-t border-border/70"
                style={{ bottom: `${(tick / top) * 100}%` }}
              />
            ))}
            <div className="absolute inset-0 flex items-end">
              {columns.map((column, index) => (
                // The whole slot is the target, not just the painted column.
                <button
                  key={column.title}
                  type="button"
                  aria-label={`${column.title}: ${series.map((s, i) => `${s.name} ${column.values[i]}`).join(", ")}`}
                  onPointerEnter={() => setActive(index)}
                  onFocus={() => setActive(index)}
                  onBlur={() => setActive(null)}
                  className="flex h-full min-w-0 flex-1 items-end justify-center px-px focus-visible:bg-muted focus-visible:outline-none"
                >
                  <span
                    aria-hidden="true"
                    className={`flex w-full max-w-6 flex-col-reverse gap-0.5 overflow-hidden rounded-t ${active === index ? "brightness-110" : ""}`}
                    style={{ height: `${(totals[index] / top) * 100}%` }}
                  >
                    {column.values.map((value, i) =>
                      value > 0 ? (
                        <span
                          key={series[i].name}
                          className="block w-full shrink basis-0"
                          style={{ flexGrow: value, background: series[i].color, minHeight: 2 }}
                        />
                      ) : null,
                    )}
                  </span>
                </button>
              ))}
            </div>
            {shown && active !== null ? (
              <div
                role="status"
                className="pointer-events-none absolute top-0 z-10 w-max rounded-lg border border-border bg-popover px-3 py-2 text-xs shadow-md"
                // Beside the pointer, flipping sides past the middle so it stays inside.
                style={
                  active < columns.length / 2
                    ? { left: `${((active + 1) / columns.length) * 100}%` }
                    : { right: `${((columns.length - active) / columns.length) * 100}%` }
                }
              >
                <p className="mb-1 text-muted-foreground">{shown.title}</p>
                {series.map((item, i) => (
                  <p key={item.name} className="flex items-center gap-2">
                    <span aria-hidden="true" className="h-0.5 w-3" style={{ background: item.color }} />
                    <span className="font-semibold tabular-nums text-foreground">{formatCount(shown.values[i])}</span>
                    <span className="text-muted-foreground">{item.name}</span>
                  </p>
                ))}
              </div>
            ) : null}
          </div>
          <div aria-hidden="true" className="mt-1 flex text-[10px] text-muted-foreground">
            {columns.map((column, index) => (
              <span key={column.title} className="relative h-4 min-w-0 flex-1">
                {index % labelEvery === 0 ? (
                  <span className="absolute left-1/2 -translate-x-1/2 whitespace-nowrap">{column.label}</span>
                ) : null}
              </span>
            ))}
          </div>
        </div>
      </div>

      <details className="text-xs">
        <summary className="cursor-pointer text-muted-foreground hover:text-foreground">View as table</summary>
        <div className="mt-2 max-h-56 overflow-auto rounded-lg border border-border">
          <table className="w-full tabular-nums">
            <caption className="sr-only">{title}</caption>
            <thead className="sticky top-0 bg-card text-left text-muted-foreground">
              <tr>
                <th className="px-3 py-1.5 font-medium">Time</th>
                {series.map((item) => (
                  <th key={item.name} className="px-3 py-1.5 text-right font-medium">
                    {item.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {columns.map((column) => (
                <tr key={column.title} className="border-t border-border/60">
                  <td className="px-3 py-1">{column.title}</td>
                  {column.values.map((value, i) => (
                    <td key={series[i].name} className="px-3 py-1 text-right">
                      {value.toLocaleString("en")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  )
}
