import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { create } from "zustand";
import { refreshSession, wsBase } from "../backend/api/client";
import { EventWireSchema } from "../backend/api/schemas";
import { useSession } from "../backend/store/session";
import { applyBackendEvent } from "./applyEvent";
import { EVENT_PAYLOADS, type EventType } from "./generated";

export type SocketStatus = "idle" | "connecting" | "open" | "closed";
export const useSocketStatus = create<{ status: SocketStatus; set(s: SocketStatus): void }>()((set) => ({ status: "idle", set: (status) => set({ status }) }));

/**
 * One WebSocket to the backend. A fresh page asks for events "from now" (its state comes over REST); a reconnect resumes
 * from the last event id it saw, so nothing is missed and nothing is applied twice.
 */
export function useEventSocket(): void {
  const qc = useQueryClient();
  const signedIn = useSession((s) => s.phase === "signed_in");
  const setStatus = useSocketStatus((s) => s.set);

  useEffect(() => {
    if (!signedIn) {
      setStatus("idle");
      return;
    }
    let ws: WebSocket | null = null;
    let stopped = false;
    let attempt = 0;
    let lastSeq = -1;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const connect = (): void => {
      setStatus("connecting");
      ws = new WebSocket(`${wsBase()}/api/v1/events/ws`);
      ws.onopen = () => {
        ws?.send(JSON.stringify({ type: "auth", token: useSession.getState().access }));
        ws?.send(JSON.stringify({ type: "subscribe", after: lastSeq }));
      };
      ws.onmessage = (msg) => {
        let raw: { type?: string; event?: unknown };
        try {
          raw = JSON.parse(String(msg.data)) as typeof raw;
        } catch {
          return;
        }
        if (raw.type === "ready") {
          attempt = 0;
          setStatus("open");
          void qc.invalidateQueries(); // resync once after (re)connecting
        } else if (raw.type === "resync") {
          ws?.close();
        } else if (raw.type === "event") {
          const parsed = EventWireSchema.safeParse(raw.event);
          if (!parsed.success) return;
          const ev = parsed.data;
          const schema = EVENT_PAYLOADS[ev.event_type as EventType] as { safeParse(v: unknown): { success: boolean } } | undefined;
          if (!schema?.safeParse(ev.payload).success) return; // unknown or malformed events are ignored
          if (ev.seq !== null) lastSeq = Math.max(lastSeq, ev.seq);
          applyBackendEvent(qc, ev);
        }
      };
      ws.onclose = (e) => {
        if (stopped) return;
        setStatus("closed");
        const retry = (): void => {
          timer = setTimeout(connect, Math.min(15_000, 1000 * 2 ** attempt++));
        };
        if (e.code === 4401) void refreshSession().then((ok) => (ok ? connect() : undefined));
        else retry();
      };
    };
    connect();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, [signedIn, qc, setStatus]);
}
