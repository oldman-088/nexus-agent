import { create } from "zustand";

// Live text of assistant messages. Keyed by (agentId, runId, messageId): never a shared "current message".
// Chunks are batched with requestAnimationFrame so a fast stream causes at most one render per frame.

export const streamKey = (agentId: string, runId: string, messageId: string): string => `${agentId}:${runId}:${messageId}`;

export interface LiveMessage {
  agentId: string;
  runId: string;
  messageId: string;
  text: string;
}

interface State {
  messages: Record<string, LiveMessage>;
  apply(batch: Array<{ agentId: string; runId: string; messageId: string; offset: number; text: string }>): void;
  clearRun(runId: string): void;
}

export const useLiveStreams = create<State>()((set) => ({
  messages: {},
  apply: (batch) =>
    set((state) => {
      const messages = { ...state.messages };
      for (const c of batch) {
        const key = streamKey(c.agentId, c.runId, c.messageId);
        const prev = messages[key] ?? { agentId: c.agentId, runId: c.runId, messageId: c.messageId, text: "" };
        if (c.offset > prev.text.length) continue; // a gap cannot be applied
        messages[key] = { ...prev, text: prev.text.slice(0, c.offset) + c.text };
      }
      // A long mission streams many messages; keep the newest ones only.
      const keys = Object.keys(messages);
      if (keys.length > 120) for (const k of keys.slice(0, keys.length - 120)) delete messages[k];
      return { messages };
    }),
  clearRun: (runId) => set((state) => ({ messages: Object.fromEntries(Object.entries(state.messages).filter(([, m]) => m.runId !== runId)) })),
}));

let pending: Array<{ agentId: string; runId: string; messageId: string; offset: number; text: string }> = [];
let scheduled = false;

export function queueChunk(agentId: string, runId: string, messageId: string, offset: number, text: string): void {
  pending.push({ agentId, runId, messageId, offset, text });
  if (scheduled) return;
  scheduled = true;
  const flush = (): void => {
    scheduled = false;
    const batch = pending;
    pending = [];
    useLiveStreams.getState().apply(batch);
  };
  if (typeof requestAnimationFrame === "function" && document.visibilityState === "visible") requestAnimationFrame(flush);
  else setTimeout(flush, 16);
}
