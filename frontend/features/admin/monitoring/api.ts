import { keepPreviousData, useQuery } from "@tanstack/react-query"

import { api, unwrap } from "@/lib/api/client"
import type { components } from "@/lib/api/schema"

export type MonitoringSummary = components["schemas"]["MonitoringSummary"]
export type TimeRange = "24h" | "7d" | "30d"

const REFRESH_MS = 30_000

export function useMonitoring(range: TimeRange) {
  return useQuery({
    queryKey: ["admin", "monitoring", range],
    queryFn: async (): Promise<MonitoringSummary> => {
      const response = await api.GET("/api/v1/admin/monitoring", {
        params: {
          // So that hours and days start where they do for the viewer.
          query: { range, utc_offset_minutes: -new Date().getTimezoneOffset() },
        },
      })
      return unwrap(response, "Could not load monitoring data")
    },
    refetchInterval: REFRESH_MS,
    // Switching ranges keeps the current charts until the new ones arrive.
    placeholderData: keepPreviousData,
  })
}
