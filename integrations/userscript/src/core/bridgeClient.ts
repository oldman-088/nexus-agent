import { parseInbound } from "../security/messages";
import { healthUrl, isLoopbackBridge } from "../security/origin";
import type { InboundMessage, OutboundMessage } from "../types";
import { logger } from "./logger";

declare const GM_xmlhttpRequest:
  | ((details: { method: string; url: string; timeout?: number; onload?: () => void; onerror?: () => void; ontimeout?: () => void }) => void)
  | undefined;

/** Close codes (docs/PROTOCOL.md). */
export const CLOSE = {
  BAD_MESSAGE: 4400,
  BAD_CREDENTIAL: 4401,
  ORIGIN_REFUSED: 4403,
  NOT_REGISTERED: 4404,
  HEARTBEAT_TIMEOUT: 4408,
  REPLACED: 4409,
  REVOKED: 4410,
  SCRIPT_TOO_OLD: 4426,
} as const;

export interface BridgeClientEvents {
  onOpen(): void;
  onMessage(msg: InboundMessage): void;
  /** Returns the delay before reconnecting, or null to stop. */
  onClose(code: number, everWelcomed: boolean): number | null;
}

export function backoffDelay(attempt: number, base = 1000, max = 30_000): number {
  return Math.min(max, base * 2 ** Math.max(0, attempt));
}

/** WebSocket client with exponential backoff and a heartbeat that renews the short-lived session token. */
export class BridgeClient {
  private ws: WebSocket | null = null;
  private attempt = 0;
  private heartbeat: ReturnType<typeof setInterval> | null = null;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private sessionToken: string | null = null;
  private welcomed = false;
  private closed = false;

  constructor(
    private readonly url: string,
    private readonly events: BridgeClientEvents,
  ) {
    if (!isLoopbackBridge(url)) throw new Error("The NEXUS bridge must run on this machine (127.0.0.1).");
  }

  connect(): void {
    if (this.closed) return;
    this.probe(() => this.open());
  }

  /** Checks /health first (GM_xmlhttpRequest, allowed by @connect 127.0.0.1) to avoid noisy failed sockets. */
  private probe(next: () => void): void {
    if (typeof GM_xmlhttpRequest !== "function") {
      next();
      return;
    }
    let done = false;
    const fail = (): void => {
      if (done) return;
      done = true;
      this.scheduleReconnect(backoffDelay(this.attempt++));
    };
    GM_xmlhttpRequest({
      method: "GET",
      url: healthUrl(this.url),
      timeout: 3000,
      onload: () => {
        if (done) return;
        done = true;
        next();
      },
      onerror: fail,
      ontimeout: fail,
    });
  }

  private open(): void {
    const ws = new WebSocket(this.url);
    this.ws = ws;
    this.welcomed = false;
    ws.onopen = () => this.events.onOpen();
    ws.onmessage = (ev) => {
      const msg = parseInbound(ev.data);
      if (!msg) {
        logger.warn("dropped invalid bridge message");
        return;
      }
      if (msg.type === "welcome") {
        this.welcomed = true;
        this.attempt = 0;
        this.sessionToken = msg.session_token;
        this.startHeartbeat(msg.heartbeat_interval_ms);
      } else if (msg.type === "heartbeat_ack") {
        this.sessionToken = msg.session_token;
      }
      this.events.onMessage(msg);
    };
    ws.onclose = (ev) => {
      if (this.ws === ws) this.ws = null;
      this.stopHeartbeat();
      if (this.closed) return;
      const delay = this.events.onClose(ev.code, this.welcomed);
      logger.info("bridge socket closed", { code: ev.code, retry_ms: delay });
      if (delay !== null) this.scheduleReconnect(delay);
    };
  }

  nextBackoff(): number {
    return backoffDelay(this.attempt++);
  }

  private scheduleReconnect(delay: number): void {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      this.connect();
    }, delay);
  }

  private startHeartbeat(intervalMs: number): void {
    this.stopHeartbeat();
    this.heartbeat = setInterval(() => {
      if (this.sessionToken) this.send({ type: "heartbeat", session_token: this.sessionToken });
    }, intervalMs);
  }

  private stopHeartbeat(): void {
    if (this.heartbeat) clearInterval(this.heartbeat);
    this.heartbeat = null;
  }

  send(msg: OutboundMessage): void {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) this.ws.send(JSON.stringify(msg));
  }

  get connected(): boolean {
    return this.welcomed && this.ws?.readyState === WebSocket.OPEN;
  }

  close(): void {
    this.closed = true;
    this.stopHeartbeat();
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.ws?.close();
  }
}
