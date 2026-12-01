import { describe, expect, it } from "vitest";
import type { EventWire } from "../backend/api/schemas";
import { activityFor, tailText } from "./activity";

let n = 0;
const ev = (event_type: string, agent_id: string, payload: Record<string, unknown> = {}): EventWire => ({
  seq: ++n,
  event_id: `e${n}`,
  event_version: 1,
  organization_id: "o",
  run_id: "r",
  task_id: null,
  agent_id,
  correlation_id: null,
  sequence: n,
  event_type,
  timestamp: "2026-12-01T00:00:00Z",
  source_runtime: "software_team",
  payload,
});

describe("activityFor", () => {
  it("turns a started and a finished tool event into one line", () => {
    const out = activityFor(
      [ev("tool.execution.started", "a", { call_id: "c1", tool: "shell" }), ev("tool.execution.completed", "a", { call_id: "c1", tool: "shell", duration_ms: 120 })],
      "a",
    );
    expect(out).toEqual([{ id: "c1", code: "tool", name: "shell", status: "ok", ms: 120 }]);
  });

  it("shows a call that is still running and one that failed", () => {
    const out = activityFor(
      [
        ev("tool.execution.started", "a", { call_id: "c1", tool: "python_exec" }),
        ev("tool.execution.started", "a", { call_id: "c2", tool: "shell" }),
        ev("tool.execution.failed", "a", { call_id: "c2", tool: "shell", duration_ms: 5 }),
      ],
      "a",
    );
    expect(out.map((x) => x.status)).toEqual(["running", "failed"]);
  });

  it("keeps only this agent's events and the newest ones", () => {
    const events = [ev("task.started", "b"), ...Array.from({ length: 10 }, (_v, i) => ev("tool.execution.completed", "a", { call_id: `x${i}`, tool: `t${i}`, duration_ms: 1 }))];
    const out = activityFor(events, "a", 3);
    expect(out.map((x) => x.name)).toEqual(["t7", "t8", "t9"]);
  });

  it("records waits, task changes and failures", () => {
    const out = activityFor([ev("agent.waiting", "a", { reason: "queued" }), ev("task.completed", "a"), ev("agent.failed", "a", { message: "boom" })], "a");
    expect(out.map((x) => x.code)).toEqual(["waiting", "task_completed", "agent_failed"]);
    expect(out[2]?.status).toBe("failed");
  });
});

describe("tailText", () => {
  it("returns short text unchanged and marks a cut for long text", () => {
    expect(tailText("abc", 10)).toBe("abc");
    const long = Array.from({ length: 500 }, (_v, i) => `line ${i}`).join("\n");
    const out = tailText(long, 100);
    expect(out.startsWith("…\n")).toBe(true);
    expect(out.endsWith("line 499")).toBe(true);
    expect(out.length).toBeLessThan(120);
  });
});
