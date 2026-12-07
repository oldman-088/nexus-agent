import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { keys } from "@/features/backend/api/queries";
import type { EventWire } from "@/features/backend/api/schemas";
import { applyBackendEvent } from "@/features/events/applyEvent";
import { EVENT_PAYLOADS } from "@/features/events/generated";
import { renderMarkdown } from "@/lib/sanitize";
import { currentStep, lastWaiting, pauseReason, toolSteps } from "./derive";
import { queueChunk, streamKey, useLiveStreams } from "./store/streams";

const ev = (type: string, payload: Record<string, unknown>, extra: Partial<EventWire> = {}): EventWire => ({
  seq: 1, event_id: `e-${Math.random()}`, event_version: 1, organization_id: "o", run_id: "r1", task_id: null, agent_id: "a1",
  correlation_id: "r1", sequence: 1, event_type: type, timestamp: "2026-01-01T00:00:00.000Z", source_runtime: "native", payload, ...extra,
});

describe("renderMarkdown (sanitized)", () => {
  it("removes scripts, handlers and javascript: links", () => {
    const html = renderMarkdown('hi <script>alert(1)</script> <img src=x onerror=alert(1)> [x](javascript:alert(1)) <iframe src="http://x"></iframe>');
    expect(html).not.toMatch(/<script|onerror|<img|<iframe|javascript:/i);
  });
  it("keeps formatting, forces safe links and marks blocks dir=auto", () => {
    const html = renderMarkdown("**bold** مرحبا\n\n[site](https://example.com)\n\n```\ncode\n```");
    expect(html).toContain("<strong>bold</strong>");
    expect(html).toContain('rel="noopener noreferrer"');
    expect(html).toContain('target="_blank"');
    expect(html).toMatch(/<p dir="auto">/);
    expect(html).toContain("<pre><code>");
  });
});

describe("toolSteps", () => {
  it("builds one card per call id through approval, execution and result", () => {
    const events = [
      ev("approval.requested", { approval_id: "ap1", call_id: "c1", tool: "http_get", input: { url: "http://x" } }),
      ev("tool.execution.started", { call_id: "c1", tool: "http_get", input: { url: "http://x" } }),
      ev("tool.execution.completed", { call_id: "c1", tool: "http_get", output: { status: 200 }, duration_ms: 12 }),
      ev("tool.execution.failed", { call_id: "c2", tool: "calculator", code: "rejected", message: "no", duration_ms: 0 }),
    ];
    const steps = toolSteps(events);
    expect(steps.map((s) => [s.callId, s.status])).toEqual([["c1", "completed"], ["c2", "rejected"]]);
    expect(steps[0]?.approvalId).toBe("ap1");
    expect(toolSteps(events.slice(0, 1))[0]?.status).toBe("waiting_approval");
  });
  it("tracks waiting hints and pause reasons", () => {
    expect(lastWaiting([ev("agent.waiting", { reason: "queued", position: 2 })])).toEqual({ reason: "queued", position: 2 });
    expect(lastWaiting([ev("agent.waiting", { reason: "queued", position: 2 }), ev("browser.resumed", { tab_id: "t" })])).toBeNull();
    expect(pauseReason([ev("run.paused", { reason: "worker_restart" })])).toBe("worker_restart");
    expect(pauseReason([ev("run.paused", { reason: "x" }), ev("run.resumed", { resend: false })])).toBeNull();
  });
});

describe("live streams", () => {
  beforeEach(() => useLiveStreams.setState({ messages: {} }));
  it("are keyed by agent, run and message and apply offsets", async () => {
    vi.useFakeTimers();
    queueChunk("a1", "r1", "m1", 0, "Hel");
    queueChunk("a1", "r1", "m1", 3, "lo");
    queueChunk("a1", "r2", "m1", 0, "other run");
    queueChunk("a1", "r1", "m1", 99, "gap ignored");
    await vi.advanceTimersByTimeAsync(20);
    const m = useLiveStreams.getState().messages;
    expect(m[streamKey("a1", "r1", "m1")]?.text).toBe("Hello");
    expect(m[streamKey("a1", "r2", "m1")]?.text).toBe("other run");
    useLiveStreams.getState().clearRun("r1");
    expect(Object.keys(useLiveStreams.getState().messages)).toEqual([streamKey("a1", "r2", "m1")]);
    vi.useRealTimers();
  });
});

describe("applyBackendEvent", () => {
  it("appends persisted events to the run's cache once and never stores stream chunks", () => {
    const qc = new QueryClient();
    qc.setQueryData<EventWire[]>(keys.runEvents("r1"), []);
    const done = ev("tool.execution.completed", { call_id: "c", tool: "t", output: {}, duration_ms: 1 }, { seq: 7 });
    applyBackendEvent(qc, done);
    applyBackendEvent(qc, done); // replay after a reconnect: no duplicate
    expect(qc.getQueryData<EventWire[]>(keys.runEvents("r1"))).toHaveLength(1);
    applyBackendEvent(qc, ev("agent.stream", { message_id: "m", offset: 0, text: "x" }, { seq: null }));
    expect(qc.getQueryData<EventWire[]>(keys.runEvents("r1"))).toHaveLength(1);
  });
  it("generated schemas reject malformed payloads", () => {
    expect(EVENT_PAYLOADS["run.failed"].safeParse({ code: "x" }).success).toBe(false);
    expect(EVENT_PAYLOADS["run.failed"].safeParse({ code: "x", message: "y" }).success).toBe(true);
  });
});

describe("currentStep", () => {
  it("is one more than the model answers received", () => {
    expect(currentStep([])).toBe(1);
    expect(currentStep([ev("provider.response.received", {}), ev("tool.execution.completed", {}), ev("provider.response.received", {})])).toBe(3);
  });
});
