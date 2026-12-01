import type { TestBackend } from "./backend";

export interface Seed {
  connectionId: string;
  agentIds: { manager: string; coderA: string; coderB: string; reviewer: string };
  teamId: string;
}

/** A demo-model team created through the API (the UI paths are covered in mission.spec.ts). */
export async function seedTeam(backend: TestBackend, delay = 40): Promise<Seed> {
  const conn = (await backend.api<{ id: string }>("/connections", { method: "POST", body: { kind: "custom", name: "Demo model", config: { engine: "demo", delay_ms: delay } } })).data;
  const mk = async (name: string, color: string): Promise<string> =>
    (await backend.api<{ id: string }>("/agents", { method: "POST", body: { name, role: name, avatar_color: color, connection_id: conn.id } })).data.id;
  const [manager, coderA, coderB, reviewer] = [await mk("Planner", "#a78bfa"), await mk("Coder A", "#34d399"), await mk("Coder B", "#38bdf8"), await mk("Reviewer", "#f59e0b")] as [string, string, string, string];
  const team = (
    await backend.api<{ id: string }>("/teams", {
      method: "POST",
      body: { name: "Dev team", pattern: "hierarchical", members: [{ agent_id: manager, role: "manager" }, { agent_id: coderA, role: "coder", capabilities: ["python"] }, { agent_id: coderB, role: "coder", capabilities: ["python"] }, { agent_id: reviewer, role: "reviewer" }] },
    })
  ).data;
  return { connectionId: conn.id, agentIds: { manager, coderA, coderB, reviewer }, teamId: team.id };
}

export async function startMission(backend: TestBackend, teamId: string, objective: string, auto = true): Promise<{ id: string; run_id: string }> {
  return (await backend.api<{ id: string; run_id: string }>("/missions", { method: "POST", body: { team_id: teamId, title: "Greeter", objective, auto_approve_plan: auto } })).data;
}

export async function approvePending(backend: TestBackend): Promise<number> {
  const pending = (await backend.api<{ approvals: Array<{ id: string }> }>("/approvals")).data.approvals;
  for (const a of pending) await backend.api(`/approvals/${a.id}/approve`, { method: "POST", body: {} });
  return pending.length;
}

export async function missionStatus(backend: TestBackend, id: string): Promise<string> {
  return (await backend.api<{ mission: { status: string } }>(`/missions/${id}`)).data.mission.status;
}

/** Keep approving merges until the mission reaches one of the given states. */
export async function finish(backend: TestBackend, id: string, until = ["completed", "failed", "cancelled"], ms = 120_000): Promise<string> {
  const deadline = Date.now() + ms;
  let status = "";
  while (Date.now() < deadline) {
    status = await missionStatus(backend, id);
    if (until.includes(status)) return status;
    await approvePending(backend);
    await new Promise((r) => setTimeout(r, 150));
  }
  throw new Error(`mission stuck in ${status}`);
}
