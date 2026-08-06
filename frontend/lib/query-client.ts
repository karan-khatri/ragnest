import { QueryClient } from "@tanstack/react-query"

// Module-level singleton, not created inside a component with useState: logout()
// (features/auth/api.ts) needs to call queryClient.clear() from outside React so
// a previous user's cached workspace/document/conversation data can never leak
// into the next session on the same device. Safe here because this app has no
// server-side rendering that fetches through this client - every consumer is a
// "use client" component, so there's no cross-request sharing risk.
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})
