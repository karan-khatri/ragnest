/** "850 ms", "4.2 s", "1 min 37 s". A dash when there is nothing to report. */
export function formatDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return "–"
  if (ms < 1000) return `${ms} ms`
  const seconds = ms / 1000
  if (seconds < 59.95) return `${seconds.toFixed(seconds < 9.95 ? 1 : 0)} s`
  const whole = Math.round(seconds)
  return `${Math.floor(whole / 60)} min ${whole % 60} s`
}

const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 })
const full = new Intl.NumberFormat("en")

/** In full below 10,000, then "12.9K". */
export function formatCount(value: number): string {
  return value < 10_000 ? full.format(value) : compact.format(value)
}

/** A round axis maximum at or above `value`, split into whole steps. */
export function axisTicks(value: number): number[] {
  if (value <= 0) return [0, 1]
  const rough = value / 4
  const magnitude = 10 ** Math.floor(Math.log10(rough))
  const step = Math.max([1, 2, 5, 10].map((m) => m * magnitude).find((s) => s >= rough) ?? magnitude * 10, 1)
  const ticks = [0]
  while (ticks[ticks.length - 1] < value) ticks.push(ticks[ticks.length - 1] + step)
  return ticks
}

export function formatTime(iso: string): string {
  return new Date(iso).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  })
}
