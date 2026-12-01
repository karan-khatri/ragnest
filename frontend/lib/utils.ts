import { clsx, type ClassValue } from 'clsx'
import { twMerge } from 'tailwind-merge'

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs))
}

const relativeTimeFormatter = new Intl.RelativeTimeFormat("en", { numeric: "auto" })

/** Formats an ISO timestamp as a short relative time, e.g. "2h ago", "Yesterday". */
export function formatRelativeTime(isoTimestamp: string): string {
  const date = new Date(isoTimestamp)
  const diffSeconds = Math.round((date.getTime() - Date.now()) / 1000)
  const diffMinutes = Math.round(diffSeconds / 60)
  const diffHours = Math.round(diffMinutes / 60)
  const diffDays = Math.round(diffHours / 24)

  if (Math.abs(diffSeconds) < 60) return "just now"
  if (Math.abs(diffMinutes) < 60) return relativeTimeFormatter.format(diffMinutes, "minute")
  if (Math.abs(diffHours) < 24) return relativeTimeFormatter.format(diffHours, "hour")
  if (Math.abs(diffDays) < 7) return relativeTimeFormatter.format(diffDays, "day")
  return date.toLocaleDateString()
}

/** Derives a short conversation title from its first message, until the backend supports real titles. */
export function deriveConversationTitle(title: string | null, firstMessage?: string): string {
  if (title) return title
  if (firstMessage) {
    return firstMessage.length > 40 ? `${firstMessage.slice(0, 40)}…` : firstMessage
  }
  return "New conversation"
}

/** The backend's rank rule: only a strictly more senior (lower) rank may
 * manage someone. A null rank holds no role at all - it can manage nobody, and
 * anyone with a role can manage it. */
export function outranks(myRank: number | null, theirRank: number | null): boolean {
  return myRank !== null && (theirRank === null || myRank < theirRank)
}

/** The lowest (most senior) rank among a set of held role names, or
 * undefined if none of them match a known role - used to highlight which of
 * a user's/member's badges represents their most senior standing. */
export function getMostSeniorRank(
  roleNames: string[],
  rankByName: Map<string, number>,
): number | undefined {
  let mostSenior: number | undefined
  for (const name of roleNames) {
    const rank = rankByName.get(name)
    if (rank !== undefined && (mostSenior === undefined || rank < mostSenior)) {
      mostSenior = rank
    }
  }
  return mostSenior
}
