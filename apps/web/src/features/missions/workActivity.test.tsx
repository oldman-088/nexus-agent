import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import i18n from "@/i18n";
import type { EventWire } from "../backend/api/schemas";
import { FormationCard } from "./FormationCard";
import { sentBackOf, stepsOf } from "./workActivity";

let n = 0;
const ev = (event_type: string, payload: Record<string, unknown>, task_id: string | null = "t1"): EventWire =>
  ({ seq: ++n, event_id: `e${n}`, event_version: 1, organization_id: "o", run_id: "r", task_id, agent_id: "a", correlation_id: "r", sequence: n, event_type, timestamp: "", source_runtime: "workforce", payload }) as EventWire;
const call = (id: string, tool: string, done: Record<string, unknown>, failed?: Record<string, unknown>): EventWire[] => [
  ev("tool.execution.started", { call_id: id, tool: `workforce.${tool}`, input: { path: "a.py" } }),
  failed ? ev("tool.execution.failed", { call_id: id, tool: `workforce.${tool}`, ...failed, duration_ms: 1 }) : ev("tool.execution.completed", { call_id: id, tool: `workforce.${tool}`, output: done, duration_ms: 1 }),
];

describe("what a worker did, from the recorded events", () => {
  it("keeps one entry per call, in order, with its outcome", () => {
    const steps = stepsOf(
      [...call("c1", "write", { text: "wrote a.py" }), ...call("c2", "run", { text: "exit 1", status: "fail" }), ...call("c3", "run", { text: "NOT RUN", status: "not_run" }), ...call("c4", "run", { text: "OK", status: "pass" })],
      "t1",
    );
    expect(steps.map((s) => [s.tool, s.outcome])).toEqual([["write", null], ["run", "fail"], ["run", "not_run"], ["run", "pass"]]);
  });
  it("shows a refused call as failed with its code, and ignores other tasks and other tools", () => {
    const steps = stepsOf([...call("c1", "run", {}, { code: "permission_denied", message: "not permitted" }), ev("tool.execution.started", { call_id: "x", tool: "web.fetch", input: {} }), ...call("c9", "list", { text: "" }).map((e) => ({ ...e, task_id: "t2" }))], "t1");
    expect(steps).toHaveLength(1);
    expect(steps[0]).toMatchObject({ state: "failed", code: "permission_denied" });
  });
  it("an unknown outcome string is not shown as a pass", () => {
    expect(stepsOf(call("c1", "run", { text: "", status: "great" }), "t1")[0]?.outcome).toBeNull();
  });
});

describe("the formation card", () => {
  afterEach(cleanup);
  beforeEach(async () => {
    await i18n.changeLanguage("en");
  });
  const formed = {
    workers: [
      { agent_id: "a1", name: "Real", role: "coder", connection: { provider: "ollama", model: "qwen", mock: false } },
      { agent_id: "a2", name: "Fake", role: "coder", connection: { provider: "custom", model: "", mock: true } },
    ],
    skipped: [{ agent_id: "a3", name: "Off", reason: "connection_offline" }, { agent_id: "a4", name: "Demo2", reason: "mock_connection" }],
    mock_workers: ["Fake"],
  };
  it("tells a real model from a demo one and lists who was skipped, with the reason", () => {
    render(<FormationCard formed={formed} />);
    const rows = screen.getAllByTestId("formation-worker");
    expect(rows.map((r) => r.getAttribute("data-mock"))).toEqual(["0", "1"]);
    expect(screen.getByText("ollama / qwen")).toBeTruthy();
    expect(screen.getByText("Real model")).toBeTruthy();
    expect(screen.getByText("Demo model (a script)")).toBeTruthy();
    expect(screen.getByTestId("formation-demo-warning")).toBeTruthy();
    expect(screen.getByText("Connection is offline")).toBeTruthy();
    expect(screen.getByText("Only a demo model (real models required)")).toBeTruthy();
  });
  it("is absent when nothing was recorded", () => {
    render(<FormationCard formed={null} />);
    expect(screen.queryByTestId("formation-card")).toBeNull();
  });
});

describe("correction cycles", () => {
  it("lists the attempts of this task that were sent back, and says whether another followed", () => {
    const events = [
      ev("task.failed", { task_id: "t1", code: "CHECKS_FAILED", message: "a check failed", attempt: 1, will_retry: true }),
      ev("task.failed", { task_id: "t2", code: "X", message: "other task", attempt: 1, will_retry: false }, "t2"),
    ];
    expect(sentBackOf(events, "t1")).toEqual([{ attempt: 1, code: "CHECKS_FAILED", message: "a check failed", willRetry: true }]);
  });
  it("shows what a platform tool answered, and an incomplete check as its own outcome", () => {
    expect(stepsOf(call("c1", "memory_search", { results: [] }), "t1")[0]?.text).toBe('{"results":[]}');
    expect(stepsOf(call("c2", "run", { text: "", status: "incomplete" }), "t1")[0]?.outcome).toBe("incomplete");
  });
});
