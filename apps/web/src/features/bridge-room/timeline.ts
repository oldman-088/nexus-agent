import type { Task, TeamMember } from "../backend/api/teamSchemas";

export interface TimelineRow {
  id: string;
  key: string;
  title: string;
  status: Task["status"];
  /** The finer state from the backend (falls back to the stored status). */
  state: string;
  worker: string;
  attempts: number;
  /** Seconds the task has run (so far, or in total). Null before it starts. */
  seconds: number | null;
  dependsOn: string[];
  errorCode: string | null;
}

/** One row per live task, from persisted task records only (replaced tasks are history, not progress). */
export function timelineRows(tasks: Task[], members: TeamMember[], nowSec: number): TimelineRow[] {
  const name = (id: string | null): string => members.find((m) => m.agent_id === id)?.agent_name ?? "";
  return tasks
    .filter((t) => t.status !== "replaced")
    .map((t) => ({
      id: t.id,
      key: t.key,
      title: t.title,
      status: t.status,
      state: t.state ?? t.status,
      worker: name(t.assigned_agent_id),
      attempts: t.attempts,
      seconds: t.started_at ? Math.max(0, Math.round((t.finished_at ?? nowSec) - t.started_at)) : null,
      dependsOn: t.depends_on,
      errorCode: t.error?.code ?? null,
    }));
}

/** Counts per status plus how many run at the same moment. */
export function timelineTotals(rows: TimelineRow[]): { total: number; done: number; running: number; failed: number } {
  return {
    total: rows.length,
    done: rows.filter((r) => r.status === "completed").length,
    running: rows.filter((r) => r.status === "running").length,
    failed: rows.filter((r) => r.status === "failed").length,
  };
}
