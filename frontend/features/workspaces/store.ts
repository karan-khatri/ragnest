"use client"

import { create } from "zustand"

interface WorkspaceState {
  activeWorkspaceId: string | null
  setActiveWorkspaceId: (workspaceId: string) => void
}

const ACTIVE_WORKSPACE_KEY = "ragnest.activeWorkspaceId"

function getStoredActiveWorkspaceId(): string | null {
  if (typeof window === "undefined") return null
  return window.localStorage.getItem(ACTIVE_WORKSPACE_KEY)
}

export const useWorkspaceStore = create<WorkspaceState>((set) => ({
  activeWorkspaceId: getStoredActiveWorkspaceId(),
  setActiveWorkspaceId: (workspaceId) => {
    if (typeof window !== "undefined") {
      window.localStorage.setItem(ACTIVE_WORKSPACE_KEY, workspaceId)
    }
    set({ activeWorkspaceId: workspaceId })
  },
}))
