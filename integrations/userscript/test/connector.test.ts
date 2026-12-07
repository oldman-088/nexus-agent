import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Connector } from "../src/core/connector";
import { storage } from "../src/core/storage";
import { loadAdapter } from "./helpers";

class FakeSocket {
  static instances: FakeSocket[] = [];
  static OPEN = 1;
  readyState = 0;
  sent: Record<string, unknown>[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: ((ev: { code: number }) => void) | null = null;
  constructor(public url: string) {
    FakeSocket.instances.push(this);
  }
  send(data: string): void {
    this.sent.push(JSON.parse(data));
  }
  close(): void {
    this.readyState = 3;
  }
  open(): void {
    this.readyState = 1;
    this.onopen?.();
  }
  deliver(msg: unknown): void {
    this.onmessage?.({ data: JSON.stringify(msg) });
  }
}

beforeEach(() => {
  FakeSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeSocket);
  vi.useFakeTimers({ toFake: ["setTimeout", "setInterval"] });
  Object.defineProperty(window, "location", { value: new URL("http://127.0.0.1:4500/chat"), configurable: true });
  document.body.innerHTML = '<textarea id="composer"></textarea><button id="send">Send</button>';
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  sessionStorage.clear();
  storage.clearCredentials();
  delete document.documentElement.dataset.nexusTab;
});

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

describe("connector", () => {
  it("pairs, stores the credential outside page storage, and says hello with it", () => {
    const c = new Connector({ bridgeUrl: "ws://127.0.0.1:4317/v1/userscript", version: "0.3.0" });
    c.start();
    const ws = FakeSocket.instances[0]!;
    ws.open();
    expect(ws.sent[0]).toMatchObject({ type: "hello", page_origin: "http://127.0.0.1:4500" });
    expect(ws.sent[0]).not.toHaveProperty("credential");
    expect(document.documentElement.dataset.nexusTab).toBe(ws.sent[0]!.tab_key);
    ws.deliver({ type: "pairing_required" });
    ws.deliver({ type: "paired", device_id: "dev_1", credential: "c".repeat(40) });
    expect(storage.credentials()).toEqual({ deviceId: "dev_1", credential: "c".repeat(40) });
    expect(JSON.stringify({ ...localStorage })).not.toContain("cccc");
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("cccc");
    expect(ws.sent[1]).toMatchObject({ type: "hello", device_id: "dev_1", credential: "c".repeat(40) });
  });

  it("reports an in-flight request after a reload as uncertain and never resubmits it", () => {
    storage.setInflight("req_reloaded");
    const c = new Connector({ bridgeUrl: "ws://127.0.0.1:4317/v1/userscript", version: "0.3.0" });
    c.start();
    const ws = FakeSocket.instances[0]!;
    ws.open();
    expect(ws.sent[0]).toMatchObject({ type: "hello", inflight_request_id: "req_reloaded" });
    expect(ws.sent[1]).toEqual({ type: "event", kind: "uncertain_submission", detail: "req_reloaded" });
    expect(storage.inflight()).toBeNull();
    ws.deliver(welcome());
    expect(ws.sent.filter((m) => m.type === "result")).toEqual([]);
  });

  it("carries on with an accepted request after a reload instead of reporting it uncertain", () => {
    storage.setInflight("req_accepted");
    storage.setResume({ requestId: "req_accepted", baselineTexts: [], deadline: Date.now() + 60_000, startedAt: Date.now() });
    const c = new Connector({ bridgeUrl: "ws://127.0.0.1:4317/v1/userscript", version: "0.3.0" });
    c.start();
    const ws = FakeSocket.instances[0]!;
    ws.open();
    expect(ws.sent[0]).toMatchObject({ type: "hello", inflight_request_id: "req_accepted", resuming: true });
    expect(ws.sent.some((m) => m.type === "event")).toBe(false);
    expect(storage.inflight()).toBe("req_accepted"); // kept until the answer is reported
  });

  it("does not resume a request whose time is up", () => {
    storage.setInflight("req_late");
    storage.setResume({ requestId: "req_late", baselineTexts: [], deadline: Date.now() - 1, startedAt: Date.now() - 5000 });
    const c = new Connector({ bridgeUrl: "ws://127.0.0.1:4317/v1/userscript", version: "0.3.0" });
    c.start();
    const ws = FakeSocket.instances[0]!;
    ws.open();
    expect(ws.sent[0]).not.toHaveProperty("resuming");
    expect(ws.sent[1]).toEqual({ type: "event", kind: "uncertain_submission", detail: "req_late" });
    expect(storage.resume()).toBeNull();
  });

  it("keeps a finished answer while the connection is down and sends it after reconnecting", () => {
    storage.setCredentials({ deviceId: "dev_1", credential: "c".repeat(40) });
    const c = new Connector({ bridgeUrl: "ws://127.0.0.1:4317/v1/userscript", version: "0.3.0" });
    c.start();
    const ws = FakeSocket.instances[0]!;
    ws.open();
    ws.deliver(welcome());
    ws.onclose?.({ code: 1006 });
    (c as unknown as { send(m: unknown): void }).send({ type: "result", request_id: "req_done", ok: true, content: "the answer" });
    expect(ws.sent.some((m) => m.type === "result")).toBe(false);
    expect(storage.pendingResults()).toHaveLength(1);
    vi.advanceTimersByTime(5000);
    const ws2 = FakeSocket.instances[1]!;
    ws2.open();
    expect(ws2.sent[0]).toMatchObject({ type: "hello", inflight_request_id: "req_done", resuming: true });
    ws2.deliver(welcome());
    expect(ws2.sent).toContainEqual({ type: "result", request_id: "req_done", ok: true, content: "the answer" });
    expect(storage.pendingResults()).toHaveLength(0);
  });

  it("drops invalid bridge messages", () => {
    const c = new Connector({ bridgeUrl: "ws://127.0.0.1:4317/v1/userscript", version: "0.3.0" });
    c.start();
    const ws = FakeSocket.instances[0]!;
    ws.open();
    ws.deliver({ type: "paired", device_id: "dev_1" }); // missing credential: ignored
    expect(storage.credentials()).toBeNull();
  });

  it("clears credentials on revocation and reconnects with backoff on other closes", () => {
    storage.setCredentials({ deviceId: "dev_1", credential: "c".repeat(40) });
    const c = new Connector({ bridgeUrl: "ws://127.0.0.1:4317/v1/userscript", version: "0.3.0" });
    c.start();
    const ws = FakeSocket.instances[0]!;
    ws.open();
    ws.deliver(welcome());
    ws.onclose?.({ code: 4410 });
    expect(storage.credentials()).toBeNull();
    vi.advanceTimersByTime(1000);
    expect(FakeSocket.instances.length).toBe(2);
    FakeSocket.instances[1]!.onclose?.({ code: 1006 });
    vi.advanceTimersByTime(999);
    expect(FakeSocket.instances.length).toBe(2);
    vi.advanceTimersByTime(2);
    expect(FakeSocket.instances.length).toBe(3);
  });

  it("stops retrying when the script is too old", () => {
    const c = new Connector({ bridgeUrl: "ws://127.0.0.1:4317/v1/userscript", version: "0.3.0" });
    c.start();
    FakeSocket.instances[0]!.onclose?.({ code: 4426 });
    vi.advanceTimersByTime(600_000);
    expect(FakeSocket.instances.length).toBe(1);
  });

  it("refuses to run with a non-loopback bridge", () => {
    expect(() => new Connector({ bridgeUrl: "ws://evil.example/v1/userscript", version: "0.3.0" })).toThrow();
  });
});
