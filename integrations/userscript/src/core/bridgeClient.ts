import { parseInbound } from "../security/messages";
import { healthUrl, isLoopbackBridge } from "../security/origin";
import type { InboundMessage, OutboundMessage } from "../types";
import { logger } from "./logger";

interface GmResponse {
  status: number;
  responseText: string;
}
declare const GM_xmlhttpRequest:
  | ((details: {
      method: string;
      url: string;
      timeout?: number;
      headers?: Record<string, string>;
      data?: string;
      onload?: (r: GmResponse) => void;
      onerror?: () => void;
      ontimeout?: () => void;
    }) => void)
  | undefined;

/** The part of a WebSocket the client uses. */
interface Socket {
  readyState: number;
  onopen: (() => void) | null;
  onmessage: ((ev: { data: string }) => void) | null;
  onclose: ((ev: { code: number }) => void) | null;
  send(data: string): void;
  close(): void;
}
const OPEN = 1;

/**
 * The same protocol over the userscript manager's GM_xmlhttpRequest (open / send / long poll). Providers whose page
 * CSP forbids a WebSocket to 127.0.0.1 only allow this path; the bridge runs it through the same handler.
 */
export class HttpSocket implements Socket {
  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: ((ev: { code: number }) => void) | null = null;
  private sid: string | null = null;
  private chain: Promise<void> = Promise.resolve();
  private readonly base: string;

  constructor(wsUrl: string) {
    const parsed = new URL(wsUrl);
    this.base = `http://${parsed.host}/v1/userscript/http`;
    void this.start();
  }

  private request(method: "GET" | "POST", path: string, body: string | undefined, timeout: number): Promise<GmResponse> {
    return new Promise((resolve, reject) => {
      if (typeof GM_xmlhttpRequest !== "function") {
        reject(new Error("no GM_xmlhttpRequest"));
        return;
      }
      GM_xmlhttpRequest({
        method,
        url: this.base + path,
        timeout,
        data: body,
        headers: { "X-Nexus-Origin": location.origin, "Content-Type": "text/plain" },
        onload: (r) => resolve(r),
        onerror: () => reject(new Error("network")),
        ontimeout: () => reject(new Error("timeout")),
      });
    });
  }

  private finish(code: number): void {
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.onclose?.({ code });
  }

  private async start(): Promise<void> {
    try {
      const r = await this.request("POST", "/open", "", 5000);
      if (r.status !== 200) throw new Error(`open ${r.status}`);
      this.sid = (JSON.parse(r.responseText) as { sid: string }).sid;
      this.readyState = OPEN;
      this.onopen?.();
      await this.pollLoop();
    } catch {
      this.finish(1006);
    }
  }

  private async pollLoop(): Promise<void> {
    while (this.readyState === OPEN && this.sid) {
      const r = await this.request("GET", `/${this.sid}/poll`, undefined, 40_000);
      if (r.status !== 200) {
        this.finish(1006);
        return;
      }
      const out = JSON.parse(r.responseText) as { messages: string[]; closed: { code: number } | null };
      for (const data of out.messages) this.onmessage?.({ data });
      if (out.closed) {
        this.finish(out.closed.code);
        return;
      }
    }
  }

  send(data: string): void {
    if (this.readyState !== OPEN || !this.sid) return;
    const sid = this.sid;
    this.chain = this.chain.then(() => this.request("POST", `/${sid}/send`, data, 10_000).then(() => undefined)).catch(() => undefined);
  }

  close(): void {
    if (this.sid && this.readyState === OPEN) void this.request("POST", `/${this.sid}/close`, "", 3000).catch(() => undefined);
    this.finish(1000);
  }
}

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
  private ws: Socket | null = null;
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
    const ws: Socket = typeof GM_xmlhttpRequest === "function" ? new HttpSocket(this.url) : (new WebSocket(this.url) as unknown as Socket);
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
    if (this.ws && this.ws.readyState === OPEN) this.ws.send(JSON.stringify(msg));
  }

  get connected(): boolean {
    return this.welcomed && this.ws?.readyState === OPEN;
  }

  close(): void {
    this.closed = true;
    this.stopHeartbeat();
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.ws?.close();
  }
}
