import type { EventWire } from "../backend/api/schemas";

export type StepStatus = "waiting_approval" | "running" | "completed" | "failed" | "rejected";

export interface ToolStep {
  callId: string;
  tool: string;
  input: Record<string, unknown>;
  output: Record<string, unknown> | null;
  status: StepStatus;
  errorCode: string | null;
  errorMessage: string | null;
  durationMs: number | null;
  approvalId: string | null;
}

const str = (v: unknown): string => (typeof v === "string" ? v : "");
const obj = (v: unknown): Record<string, unknown> => (v && typeof v === "object" ? (v as Record<string, unknown>) : {});

/** Tool calls of one run, built from its events (one card per call id). */
export function toolSteps(events: EventWire[]): ToolStep[] {
  const steps = new Map<string, ToolStep>();
  const get = (callId: string, tool: string): ToolStep => {
    let s = steps.get(callId);
    if (!s) {
      s = { callId, tool, input: {}, output: null, status: "running", errorCode: null, errorMessage: null, durationMs: null, approvalId: null };
      steps.set(callId, s);
    }
    return s;
  };
  for (const e of events) {
    const p = e.payload;
    const callId = str(p.call_id);
    if (!callId) continue;
    const s = get(callId, str(p.tool));
    if (e.event_type === "approval.requested") {
      s.status = "waiting_approval";
      s.input = obj(p.input);
      s.approvalId = str(p.approval_id);
    } else if (e.event_type === "tool.execution.started") {
      s.status = "running";
      s.input = obj(p.input);
    } else if (e.event_type === "tool.execution.completed") {
      s.status = "completed";
      s.output = obj(p.output);
      s.durationMs = Number(p.duration_ms ?? 0);
    } else if (e.event_type === "tool.execution.failed") {
      s.status = str(p.code) === "rejected" ? "rejected" : "failed";
      s.errorCode = str(p.code);
      s.errorMessage = str(p.message);
      s.durationMs = Number(p.duration_ms ?? 0);
    }
  }
  return [...steps.values()];
}

/** The most recent waiting hint (queued behind another request, or waiting for a person at the provider page). */
export function lastWaiting(events: EventWire[]): { reason: string; position: number | null } | null {
  let result: { reason: string; position: number | null } | null = null;
  for (const e of events) {
    if (e.event_type === "agent.waiting") result = { reason: str(e.payload.reason), position: typeof e.payload.position === "number" ? e.payload.position : null };
    else if (e.event_type === "browser.resumed" || e.event_type === "agent.message" || e.event_type.startsWith("tool.execution")) result = null;
  }
  return result;
}

/** The step the agent is on: every model answer received so far finished one step, so the running one is the next. */
export function currentStep(events: EventWire[]): number {
  return events.filter((e) => e.event_type === "provider.response.received").length + 1;
}

export function pauseReason(events: EventWire[]): string | null {
  for (let i = events.length - 1; i >= 0; i--) {
    const e = events[i];
    if (e?.event_type === "run.paused") return str(e.payload.reason);
    if (e?.event_type === "run.resumed") return null;
  }
  return null;
}
