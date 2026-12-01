import type { TeamMember } from "../backend/api/teamSchemas";

export interface Readiness {
  ok: boolean;
  manager: boolean;
  reviewer: boolean;
  worker: boolean;
}

/** A software team needs a manager, a reviewer and at least one worker. */
export function readiness(members: Array<Pick<TeamMember, "role">>): Readiness {
  const manager = members.some((m) => m.role === "manager");
  const reviewer = members.some((m) => m.role === "reviewer");
  const worker = members.some((m) => m.role !== "manager" && m.role !== "reviewer");
  return { ok: manager && reviewer && worker, manager, reviewer, worker };
}

export interface AssignRow {
  agent_id: string;
  role: string;
  capabilities: string;
}

/**
 * Adds the missing roles (manager, then worker, then reviewer) using agents that are not in the team yet.
 * Existing members are never changed, and nothing is added once the team is complete or no agent is left.
 */
export function autoAssign(rows: AssignRow[], freeAgentIds: string[]): AssignRow[] {
  const next = [...rows];
  const free = [...freeAgentIds];
  const state = readiness(next);
  const missing = [!state.manager && "manager", !state.worker && "coder", !state.reviewer && "reviewer"].filter(Boolean) as string[];
  for (const role of missing) {
    const id = free.shift();
    if (!id) break;
    next.push({ agent_id: id, role, capabilities: "" });
  }
  return next;
}
