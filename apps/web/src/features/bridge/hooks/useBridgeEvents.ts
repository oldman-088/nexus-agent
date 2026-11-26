import { type QueryClient, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { useLiveBrowser } from "@/features/live-browser/store/liveStore";
import { wsUrl } from "../api/client";
import { bridgeKeys } from "../api/queries";
import { type AppEvent, AppEventSchema, type Tab } from "../api/schemas";
import { useBridgeAuth } from "../store/bridgeAuth";
import { useEventStream } from "../store/connection";
import { queueDelta, useStreams } from "../store/streams";

/** Applies one event to exactly the queries it affects (no global refetch). */
export function applyEvent(qc: QueryClient, event: AppEvent): void {
  switch (event.type) {
    case "tab.updated": {
      const tab = event.payload;
      qc.setQueryData<Tab[]>(bridgeKeys.tabs, (old) => {
        if (!old) return old;
        const idx = old.findIndex((t) => t.tab_id === tab.tab_id);
        if (idx === -1) return [...old, tab];
        const next = old.slice();
        next[idx] = tab;
        return next;
      });
      if (!qc.getQueryData(bridgeKeys.tabs)) void qc.invalidateQueries({ queryKey: bridgeKeys.tabs });
      void qc.invalidateQueries({ queryKey: bridgeKeys.tab(tab.tab_id) });
      if (tab.state !== "WAITING_FOR_USER") useLiveBrowser.getState().clearNeedsYou(tab.tab_id);
      break;
    }
    case "tab.removed":
      qc.setQueryData<Tab[]>(bridgeKeys.tabs, (old) => old?.filter((t) => t.tab_id !== event.payload.tab_id));
      break;
    case "request.updated": {
      const r = event.payload;
      useStreams.getState().setStatus(r.request_id, r.tab_id, r.status, r.error?.code ?? null);
      if (r.status === "uncertain") void qc.invalidateQueries({ queryKey: bridgeKeys.requests("uncertain") });
      void qc.invalidateQueries({ queryKey: bridgeKeys.tab(r.tab_id) });
      break;
    }
    case "request.delta":
      queueDelta(event.payload.request_id, event.payload.tab_id, event.payload.offset, event.payload.text);
      break;
    case "pairing.updated":
      qc.setQueryData(bridgeKeys.pairing, event.payload);
      break;
    case "device.updated":
    case "device.revoked":
    case "browser.connected":
    case "browser.disconnected":
      void qc.invalidateQueries({ queryKey: bridgeKeys.devices });
      break;
    case "adapter.updated":
      void qc.invalidateQueries({ queryKey: bridgeKeys.adapters });
      break;
    case "connection.updated":
      void qc.invalidateQueries({ queryKey: bridgeKeys.connections });
      break;
    case "browser.waiting_for_user":
      useLiveBrowser.getState().show(event.payload.tab_id, { needsYou: true, reason: event.payload.reason });
      break;
    default:
      break;
  }
}

/** One WebSocket to the bridge for the whole app, with reconnection. */
export function useBridgeEvents(): void {
  const qc = useQueryClient();
  const token = useBridgeAuth((s) => s.token);
  const url = useBridgeAuth((s) => s.url);
  const setStatus = useEventStream((s) => s.set);

  useEffect(() => {
    if (!token) {
      setStatus("idle");
      return;
    }
    let ws: WebSocket | null = null;
    let stopped = false;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;

    const connect = (): void => {
      setStatus("connecting");
      ws = new WebSocket(wsUrl("/v1/app/events"));
      ws.onopen = () => ws?.send(JSON.stringify({ type: "auth", token }));
      ws.onmessage = (ev) => {
        let raw: unknown;
        try {
          raw = JSON.parse(String(ev.data));
        } catch {
          return;
        }
        const parsed = AppEventSchema.safeParse(raw);
        if (!parsed.success) return;
        if (parsed.data.type === "hello") {
          attempt = 0;
          setStatus("open");
          void qc.invalidateQueries({ queryKey: bridgeKeys.all }); // resync once after (re)connecting
          return;
        }
        applyEvent(qc, parsed.data);
      };
      ws.onclose = (ev) => {
        if (stopped) return;
        if (ev.code === 4401) {
          setStatus("unauthorized");
          return;
        }
        setStatus("closed");
        timer = setTimeout(connect, Math.min(30_000, 1000 * 2 ** attempt++));
      };
    };
    connect();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, [token, url, qc, setStatus]);
}
