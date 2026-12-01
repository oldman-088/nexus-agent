import { describe, expect, it } from "vitest";
import { adapterErrors, parseInbound } from "../src/security/messages";
import { isLoopbackBridge, originAllowed } from "../src/security/origin";
import { loadAdapter } from "./helpers";

describe("adapter loading and schema validation", () => {
  it("accepts the shipped adapters", () => {
    expect(adapterErrors(loadAdapter("mock"))).toEqual([]);
    expect(adapterErrors(loadAdapter("generic"))).toEqual([]);
    expect(adapterErrors(loadAdapter("arena"))).toEqual([]);
  });

  it("rejects an adapter with missing selectors or unknown keys", () => {
    const bad = { ...loadAdapter("mock"), selectors: { input: "#x" } };
    expect(adapterErrors(bad).length).toBeGreaterThan(0);
    const extra = { ...loadAdapter("mock"), cookies: true };
    expect(adapterErrors(extra).join(" ")).toContain("additional");
  });

  it("refuses a concurrency other than 1", () => {
    const a = loadAdapter("mock");
    a.capabilities.max_concurrency = 2;
    expect(adapterErrors(a).length).toBeGreaterThan(0);
  });
});

describe("message validation", () => {
  it("parses valid bridge messages", () => {
    expect(parseInbound(JSON.stringify({ type: "resumed" }))).toEqual({ type: "resumed" });
    const cmd = { type: "command", request_id: "req_1", name: "select_repo", args: { repo: "acme/web" }, timeout_ms: 1000 };
    expect(parseInbound(JSON.stringify(cmd))).toEqual(cmd);
  });

  it("drops unknown, malformed or extended messages", () => {
    expect(parseInbound("{not json")).toBeNull();
    expect(parseInbound(JSON.stringify({ type: "eval", code: "x" }))).toBeNull();
    expect(parseInbound(JSON.stringify({ type: "resumed", extra: 1 }))).toBeNull();
    const badCmd = { type: "command", request_id: "r", name: "delete_cookies", args: {}, timeout_ms: 1000 };
    expect(parseInbound(JSON.stringify(badCmd))).toBeNull();
    const badRepo = { type: "command", request_id: "r", name: "select_repo", args: { repo: "../x" }, timeout_ms: 1000 };
    expect(parseInbound(JSON.stringify(badRepo))).toBeNull();
  });
});

describe("origin rules", () => {
  it("only talks to a loopback bridge", () => {
    expect(isLoopbackBridge("ws://127.0.0.1:4317/v1/userscript")).toBe(true);
    expect(isLoopbackBridge("ws://evil.example/v1/userscript")).toBe(false);
    expect(isLoopbackBridge("http://127.0.0.1:4317")).toBe(false);
  });

  it("acts only on origins listed by the adapter", () => {
    const a = loadAdapter("mock");
    expect(originAllowed(a, "http://127.0.0.1:4500")).toBe(true);
    expect(originAllowed(a, "https://example.com")).toBe(false);
  });
});
