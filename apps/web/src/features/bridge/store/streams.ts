import { create } from "zustand";

// Live text of bridge requests, keyed by request id (never a shared "current message").
// Deltas are batched with requestAnimationFrame so a fast stream causes at most one render per frame.

const RANK: Record<string, number> = { queued: 0, running: 1 };

/** queued < running < any final status. */
function rank(status: string): number {
  return RANK[status] ?? 2;
}

export interface StreamEntry {
  tabId: string;
  text: string;
  status: string;
  errorCode: string | null;
}

interface StreamsState {
  entries: Record<string, StreamEntry>;
  applyBatch(batch: Array<{ requestId: string; tabId: string; offset: number; text: string }>): void;
  setStatus(requestId: string, tabId: string, status: string, errorCode: string | null): void;
  setFinal(requestId: string, tabId: string, text: string): void;
}

export const useStreams = create<StreamsState>()((set) => ({
  entries: {},
  applyBatch: (batch) =>
    set((state) => {
      const entries = { ...state.entries };
      for (const d of batch) {
        const prev = entries[d.requestId] ?? { tabId: d.tabId, text: "", status: "running", errorCode: null };
        if (d.offset > prev.text.length) continue;
        entries[d.requestId] = { ...prev, text: prev.text.slice(0, d.offset) + d.text };
      }
      return { entries };
    }),
  setStatus: (requestId, tabId, status, errorCode) =>
    set((state) => {
      const prev = state.entries[requestId];
      // Events and HTTP replies can arrive in any order: a status never moves backwards.
      if (prev && rank(status) < rank(prev.status)) return state;
      const base = prev ?? { tabId, text: "", status, errorCode };
      return { entries: { ...state.entries, [requestId]: { ...base, status, errorCode } } };
    }),
  setFinal: (requestId, tabId, text) =>
    set((state) => {
      const prev = state.entries[requestId] ?? { tabId, text: "", status: "completed", errorCode: null };
      return { entries: { ...state.entries, [requestId]: { ...prev, text } } };
    }),
}));

let pending: Array<{ requestId: string; tabId: string; offset: number; text: string }> = [];
let scheduled = false;

export function queueDelta(requestId: string, tabId: string, offset: number, text: string): void {
  pending.push({ requestId, tabId, offset, text });
  if (scheduled) return;
  scheduled = true;
  const flush = (): void => {
    scheduled = false;
    const batch = pending;
    pending = [];
    useStreams.getState().applyBatch(batch);
  };
  if (typeof requestAnimationFrame === "function" && document.visibilityState === "visible") requestAnimationFrame(flush);
  else setTimeout(flush, 16);
}
