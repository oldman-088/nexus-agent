/** A finished answer must survive a failed HTTP round trip: it stays stored until the bridge has taken it. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Connector } from "../src/core/connector";
import { storage } from "../src/core/storage";
import type { OutboundMessage } from "../src/types";
import { loadAdapter } from "./helpers";

interface Request {
  method: string;
  url: string;
  data?: string;
  onload: (r: { status: number; responseText: string }) => void;
  onerror: () => void;
}

/** The bridge's HTTP transport: open, send, long poll. ``failResult`` breaks the first result POST. */
function fakeBridge(failResult: "network" | "refused") {
  const posted: Array<{ sid: string; msg: Record<string, unknown> }> = [];
  const outbox = new Map<string, string[]>();
  const waiting = new Map<string, Request["onload"]>();
  let opened = 0;
  let failures = 1;
  const reply = (r: Request, body: unknown, status = 200): void => r.onload({ status, responseText: JSON.stringify(body) });
  const push = (sid: string, msg: unknown): void => {
    const poll = waiting.get(sid);
    if (!poll) {
      outbox.get(sid)!.push(JSON.stringify(msg));
      return;
    }
    waiting.delete(sid);
    poll({ status: 200, responseText: JSON.stringify({ messages: [JSON.stringify(msg)], closed: null }) });
  };
  const handle = (r: Request): void => {
    const path = new URL(r.url).pathname;
    const sid = path.split("/").at(-2)!;
    if (path.endsWith("/health")) return reply(r, {});
    if (path.endsWith("/open")) {
      const id = `s${++opened}`;
      outbox.set(id, []);
      return reply(r, { sid: id });
    }
    if (path.endsWith("/poll")) {
      const queued = outbox.get(sid)!.splice(0);
      if (queued.length) return reply(r, { messages: queued, closed: null });
      waiting.set(sid, r.onload);
      return;
    }
    if (path.endsWith("/close")) return reply(r, { ok: true });
    const msg = JSON.parse(r.data!) as Record<string, unknown>;
    if (msg.type === "result" && failures-- > 0) return failResult === "network" ? r.onerror() : reply(r, {}, 410);
    posted.push({ sid, msg });
    reply(r, { ok: true });
    if (msg.type === "hello") push(sid, welcome());
  };
  return { posted, handle: (r: Request) => queueMicrotask(() => handle(r)), opened: () => opened };
}

function welcome(): Record<string, unknown> {
  return {
    type: "welcome",
    protocol_version: 1,
    bridge_version: "0.1.0",
    tab_id: "tab_1",
    session_token: "s".repeat(32),
    session_expires_in_ms: 120000,
    heartbeat_interval_ms: 15000,
    adapter: loadAdapter("mock"),
    paused: false,
  };
}

beforeEach(() => {
  Object.defineProperty(window, "location", { value: new URL("http://127.0.0.1:4500/chat"), configurable: true });
});

afterEach(() => {
  vi.unstubAllGlobals();
  sessionStorage.clear();
  delete document.documentElement.dataset.nexusTab;
});

describe.each(["network", "refused"] as const)("a result whose POST fails (%s)", (failure) => {
  it("is kept and delivered on the next connection", async () => {
    const bridge = fakeBridge(failure);
    vi.stubGlobal("GM_xmlhttpRequest", bridge.handle);
    const c = new Connector({ bridgeUrl: "ws://127.0.0.1:4317/v1/userscript", version: "0.3.11" });
    c.start();
    await vi.waitFor(() => expect(bridge.posted.some((p) => p.msg.type === "hello")).toBe(true));
    await new Promise((r) => setTimeout(r, 20)); // the welcome is handled
    const result: OutboundMessage = { type: "result", request_id: "req_1", ok: true, content: "the answer" };
    (c as unknown as { send(m: OutboundMessage): void }).send(result);

    await vi.waitFor(() => expect(bridge.posted.filter((p) => p.msg.type === "result")).toHaveLength(1), { timeout: 4000 });
    const delivered = bridge.posted.find((p) => p.msg.type === "result")!;
    expect(delivered.msg).toEqual(result);
    expect(delivered.sid).toBe("s2");
    const hello = bridge.posted.find((p) => p.sid === "s2" && p.msg.type === "hello")!;
    expect(hello.msg).toMatchObject({ inflight_request_id: "req_1", resuming: true });
    await vi.waitFor(() => expect(storage.pendingResults()).toEqual([]));
  });
});
