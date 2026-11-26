import { type RefObject, useCallback, useEffect, useRef, useState } from "react";
import { z } from "zod";
import { wsUrl } from "@/features/bridge/api/client";
import { useBridgeAuth } from "@/features/bridge/store/bridgeAuth";

export type LiveStatus = "connecting" | "streaming" | "unavailable" | "closed";

const LiveMessageSchema = z.discriminatedUnion("type", [
  z.object({ type: z.literal("frame"), data: z.string(), width: z.number().nullable().optional(), height: z.number().nullable().optional() }),
  z.object({ type: z.literal("tab_info"), target_id: z.string(), url: z.string().nullable().optional(), title: z.string().nullable().optional() }),
  z.object({ type: z.literal("tabs"), tabs: z.array(z.object({ target_id: z.string(), url: z.string().nullable().optional(), title: z.string().nullable().optional() })) }),
  z.object({ type: z.literal("unavailable"), reason: z.string() }),
  z.object({ type: z.literal("error"), message: z.string() }),
]);

export interface LiveInfo {
  targetId: string | null;
  url: string;
  title: string;
}

export type LiveInput =
  | { type: "mouse"; action: "move" | "down" | "up" | "wheel"; x: number; y: number; button?: "left" | "right" | "middle" | "none"; click_count?: number; delta_x?: number; delta_y?: number }
  | { type: "key"; action: "down" | "up"; key: string; code: string; text?: string }
  | { type: "text"; text: string }
  | { type: "navigate"; url: string }
  | { type: "history"; direction: "back" | "forward" }
  | { type: "activate" }
  | { type: "list_tabs" }
  | { type: "switch"; target_id: string };

/**
 * Live view of a tab. Frames never go through React state: the latest frame is written to the <img> in a
 * requestAnimationFrame callback (at most one paint per frame), and paused while the page is hidden.
 */
export function useLiveView(tabId: string | null, enabled: boolean, imgRef: RefObject<HTMLImageElement | null>) {
  const token = useBridgeAuth((s) => s.token);
  const [status, setStatus] = useState<LiveStatus>("connecting");
  const [reason, setReason] = useState<string | null>(null);
  const [info, setInfo] = useState<LiveInfo>({ targetId: null, url: "", title: "" });
  const [tabs, setTabs] = useState<Array<{ target_id: string; url?: string | null; title?: string | null }>>([]);
  const size = useRef({ width: 0, height: 0 });
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (!enabled || !tabId || !token) return;
    let stopped = false;
    let attempt = 0;
    let timer: ReturnType<typeof setTimeout> | null = null;
    let latest: string | null = null;
    let painting = false;

    const paint = (): void => {
      painting = false;
      if (latest && imgRef.current) imgRef.current.src = `data:image/jpeg;base64,${latest}`;
      latest = null;
    };

    const connect = (): void => {
      setStatus("connecting");
      const ws = new WebSocket(wsUrl(`/v1/tabs/${tabId}/live`));
      wsRef.current = ws;
      ws.onopen = () => {
        ws.send(JSON.stringify({ type: "auth", token }));
        ws.send(JSON.stringify({ type: "list_tabs" }));
      };
      ws.onmessage = (ev) => {
        let raw: unknown;
        try {
          raw = JSON.parse(String(ev.data));
        } catch {
          return;
        }
        const parsed = LiveMessageSchema.safeParse(raw);
        if (!parsed.success) return;
        const msg = parsed.data;
        if (msg.type === "frame") {
          attempt = 0;
          setStatus("streaming");
          size.current = { width: msg.width ?? 0, height: msg.height ?? 0 };
          latest = msg.data;
          if (!painting && document.visibilityState === "visible") {
            painting = true;
            requestAnimationFrame(paint);
          }
        } else if (msg.type === "tab_info") {
          setInfo((prev) => ({ targetId: msg.target_id, url: msg.url ?? prev.url, title: msg.title ?? prev.title }));
        } else if (msg.type === "tabs") {
          setTabs(msg.tabs);
        } else if (msg.type === "unavailable") {
          stopped = true;
          setReason(msg.reason);
          setStatus("unavailable");
        }
      };
      ws.onclose = () => {
        if (wsRef.current === ws) wsRef.current = null;
        if (stopped) return;
        setStatus("closed");
        timer = setTimeout(connect, Math.min(15_000, 1000 * 2 ** attempt++));
      };
    };
    connect();
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, [enabled, tabId, token, imgRef]);

  const send = useCallback((input: LiveInput) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(input));
  }, []);

  /** Converts a pointer position on the displayed image into page CSS pixels. */
  const toPage = useCallback(
    (clientX: number, clientY: number): { x: number; y: number } | null => {
      const img = imgRef.current;
      if (!img || !size.current.width) return null;
      const rect = img.getBoundingClientRect();
      const x = ((clientX - rect.left) / rect.width) * size.current.width;
      const y = ((clientY - rect.top) / rect.height) * size.current.height;
      return { x: Math.max(0, x), y: Math.max(0, y) };
    },
    [imgRef],
  );

  return { status, reason, info, tabs, send, toPage };
}
