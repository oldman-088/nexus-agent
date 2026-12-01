import type { EventWire } from "../backend/api/schemas";

export type ActivityCode = "tool" | "task_started" | "task_completed" | "task_failed" | "waiting" | "agent_failed";

export interface Activity {
  id: string;
  code: ActivityCode;
  /** Tool name, wait reason or error text. */
  name: string;
  status: "running" | "ok" | "failed";
  ms: number | null;
}

const str = (v: unknown): string => (typeof v === "string" ? v : "");

/**
 * What one agent has done, newest last: tool calls (a started and its finished event become one line), task
 * changes, waits and failures. Built only from the persisted events of the run, so a reload shows the same list.
 */
export function activityFor(events: EventWire[], agentId: string, limit = 6): Activity[] {
  const out: Activity[] = [];
  const byCall = new Map<string, Activity>();
  for (const e of events) {
    if (e.agent_id !== agentId) continue;
    const p = e.payload;
    switch (e.event_type) {
      case "tool.execution.started": {
        const a: Activity = { id: str(p.call_id) || e.event_id, code: "tool", name: str(p.tool), status: "running", ms: null };
        byCall.set(a.id, a);
        out.push(a);
        break;
      }
      case "tool.execution.completed":
      case "tool.execution.failed": {
        const status = e.event_type === "tool.execution.completed" ? "ok" : "failed";
        const ms = typeof p.duration_ms === "number" ? p.duration_ms : null;
        const known = byCall.get(str(p.call_id));
        if (known) {
          known.status = status;
          known.ms = ms;
        } else out.push({ id: str(p.call_id) || e.event_id, code: "tool", name: str(p.tool), status, ms });
        break;
      }
      case "task.started":
        out.push({ id: e.event_id, code: "task_started", name: "", status: "ok", ms: null });
        break;
      case "task.completed":
        out.push({ id: e.event_id, code: "task_completed", name: "", status: "ok", ms: null });
        break;
      case "task.failed":
        out.push({ id: e.event_id, code: "task_failed", name: str(p.message).slice(0, 80), status: "failed", ms: null });
        break;
      case "agent.waiting":
        out.push({ id: e.event_id, code: "waiting", name: str(p.reason), status: "running", ms: null });
        break;
      case "agent.failed":
        out.push({ id: e.event_id, code: "agent_failed", name: str(p.message).slice(0, 80), status: "failed", ms: null });
        break;
      default:
        break;
    }
  }
  return out.slice(-Math.max(1, limit));
}

/** The end of a long live text, cut at a line start when possible, with a mark that something was cut. */
export function tailText(text: string, max = 3000): string {
  if (text.length <= max) return text;
  const cut = text.slice(-max);
  const nl = cut.indexOf("\n");
  return `…\n${nl >= 0 && nl < 200 ? cut.slice(nl + 1) : cut}`;
}
