import type { EventWire } from "../backend/api/schemas";

/** What a check reported. "incomplete" (not everything was checked) and "not_run" are their own outcomes: neither is
 * a pass nor a failure. */
export type Outcome = "pass" | "fail" | "incomplete" | "not_run";

export interface WorkStep {
  callId: string;
  tool: string; // list | read | write | run
  input: Record<string, unknown>;
  state: "running" | "done" | "failed";
  outcome: Outcome | null;
  text: string;
  code: string | null;
}

const PREFIX = "workforce.";
const OUTCOMES = new Set(["pass", "fail", "incomplete", "not_run"]);
const rec = (v: unknown): Record<string, unknown> => (v && typeof v === "object" ? (v as Record<string, unknown>) : {});

/** The tool calls one task's worker made, in order, built only from the mission's recorded events. */
export function stepsOf(events: EventWire[], taskId: string): WorkStep[] {
  const steps = new Map<string, WorkStep>();
  for (const ev of events) {
    if (ev.task_id !== taskId || !ev.event_type.startsWith("tool.execution.")) continue;
    const p = rec(ev.payload);
    const tool = String(p.tool ?? "");
    if (!tool.startsWith(PREFIX)) continue;
    const callId = String(p.call_id ?? "");
    const step = steps.get(callId) ?? { callId, tool: tool.slice(PREFIX.length), input: {}, state: "running", outcome: null, text: "", code: null };
    if (ev.event_type === "tool.execution.started") step.input = rec(p.input);
    if (ev.event_type === "tool.execution.completed") {
      const out = rec(p.output);
      step.state = "done";
      // a file tool answers with text; a platform tool with its own object
      step.text = typeof out.text === "string" ? out.text : Object.keys(out).length ? JSON.stringify(out) : "";
      step.outcome = typeof out.status === "string" && OUTCOMES.has(out.status) ? (out.status as Outcome) : null;
    }
    if (ev.event_type === "tool.execution.failed") {
      step.state = "failed";
      step.code = String(p.code ?? "");
      step.text = String(p.message ?? "");
    }
    steps.set(callId, step);
  }
  return [...steps.values()];
}

/** An attempt that did not become a result: why it was sent back, and whether another one followed. */
export interface SentBack {
  attempt: number;
  code: string;
  message: string;
  willRetry: boolean;
}

export function sentBackOf(events: EventWire[], taskId: string): SentBack[] {
  return events
    .filter((ev) => ev.event_type === "task.failed" && (ev.task_id === taskId || rec(ev.payload).task_id === taskId))
    .map((ev) => {
      const p = rec(ev.payload);
      return { attempt: Number(p.attempt ?? 0), code: String(p.code ?? ""), message: String(p.message ?? ""), willRetry: p.will_retry === true };
    });
}
