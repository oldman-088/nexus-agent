import { SUCCEEDED } from "../missions/statusTone";
import type { Approval, EventWire } from "../backend/api/schemas";
import type { Mission, PullRequest, Task, TeamMember } from "../backend/api/teamSchemas";

export type StationState = "idle" | "thinking" | "writing" | "needs_human" | "done";
export type Phase = "idle" | "plan" | "build" | "review" | "merge" | "done";
export const PHASES: Phase[] = ["plan", "build", "review", "merge"];

export interface Station {
  agentId: string;
  name: string;
  color: string;
  role: "manager" | "reviewer" | "worker";
  roleName: string;
  state: StationState;
  taskTitle: string | null;
  taskKey: string | null;
  branch: string | null;
  prNumber: number | null;
  lines: string[];
  /** The whole live text of its newest message (the windows view shows the tail). */
  liveText: string;
}

const roleKind = (role: string): Station["role"] => (role === "manager" ? "manager" : role === "reviewer" ? "reviewer" : "worker");
const lastLines = (text: string | undefined, n = 8): string[] => (text ? text.split("\n").slice(-n) : []);

export function derivePhase(mission: Mission, tasks: Task[], prs: PullRequest[], pending: Approval[]): Phase {
  if (SUCCEEDED.has(mission.status)) return "done";
  if (["planning", "awaiting_clarification", "awaiting_plan_approval"].includes(mission.status)) return "plan";
  if (["failed", "cancelled", "paused", "recovering", "needs_intervention"].includes(mission.status)) return "idle";
  if (pending.some((a) => a.tool === "merge_pr")) return "merge";
  if (prs.some((p) => p.status === "open")) return "review";
  if (tasks.some((t) => t.status === "running" || t.status === "pending")) return "build";
  return mission.status === "aggregating" ? "merge" : "idle";
}

/** Who is doing what right now, from the mission's data and the live text of each agent. */
export function deriveStations(
  members: TeamMember[],
  mission: Mission,
  tasks: Task[],
  prs: PullRequest[],
  pending: Approval[],
  liveText: Record<string, string>,
): Station[] {
  const needsHuman = new Set(pending.map((a) => a.agent_id));
  const waitingOwner = ["awaiting_clarification", "awaiting_plan_approval", "needs_intervention"].includes(mission.status);
  return members.map((m) => {
    const kind = roleKind(m.role);
    const running = tasks.find((t) => t.status === "running" && t.assigned_agent_id === m.agent_id);
    const pr = running?.pr_id ? prs.find((p) => p.id === running.pr_id) : undefined;
    let state: StationState = "idle";
    if (needsHuman.has(m.agent_id) || (kind === "manager" && waitingOwner)) state = "needs_human";
    else if (kind === "worker" && running) state = "writing";
    else if (kind === "manager" && (mission.status === "planning" || mission.status === "aggregating")) state = "thinking";
    else if (kind === "reviewer" && prs.some((p) => p.status === "open")) state = "thinking";
    else if (SUCCEEDED.has(mission.status)) state = "done";
    return {
      agentId: m.agent_id,
      name: m.agent_name,
      color: m.avatar_color,
      role: kind,
      roleName: m.role,
      state,
      taskTitle: running?.title ?? null,
      taskKey: running?.key ?? null,
      branch: running?.branch ?? null,
      prNumber: pr?.number ?? null,
      lines: lastLines(liveText[m.agent_id]),
      liveText: liveText[m.agent_id] ?? "",
    };
  });
}

/** Latest streamed text per agent for one run (the newest message wins). */
export function liveTextByAgent(messages: Record<string, { agentId: string; runId: string; text: string }>, runId: string | null): Record<string, string> {
  const out: Record<string, string> = {};
  if (!runId) return out;
  for (const m of Object.values(messages)) if (m.runId === runId) out[m.agentId] = m.text;
  return out;
}

export function missionStart(mission: Mission, events: EventWire[]): number | null {
  if (mission.started_at) return mission.started_at;
  const first = events.find((e) => e.event_type === "run.started");
  return first ? Date.parse(first.timestamp) / 1000 : null;
}
