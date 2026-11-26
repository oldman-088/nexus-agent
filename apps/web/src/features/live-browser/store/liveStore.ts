import { create } from "zustand";

interface LiveState {
  tabId: string | null;
  open: boolean;
  /** Opened because the agent needs the owner (shows the banner and Resume). */
  needsYou: boolean;
  reason: string | null;
  show(tabId: string, opts?: { needsYou?: boolean; reason?: string | null }): void;
  close(): void;
  clearNeedsYou(tabId: string): void;
}

export const useLiveBrowser = create<LiveState>()((set, get) => ({
  tabId: null,
  open: false,
  needsYou: false,
  reason: null,
  show: (tabId, opts = {}) => set({ tabId, open: true, needsYou: Boolean(opts.needsYou), reason: opts.reason ?? null }),
  close: () => set({ open: false }),
  clearNeedsYou: (tabId) => {
    if (get().tabId === tabId) set({ needsYou: false, reason: null });
  },
}));
