import { describe, expect, it } from "vitest";
import type { Approval } from "../backend/api/schemas";
import type { Mission, PullRequest, Task, TeamMember } from "../backend/api/teamSchemas";
import { derivePhase, deriveStations, liveTextByAgent } from "./stations";

const mission = (status: Mission["status"]): Mission => ({
  id: "m", team_id: "t", title: "M", objective: "o", status, auto_approve_plan: false, limits: {}, plan_warnings: [], plan_revision: 1, clarification: null,
  run_id: "r", summary: null, error: null, repo_path: "/x", pause_reason: null, replans: 0, created_at: 1, started_at: 10, finished_at: null,
});
const task = (key: string, status: Task["status"], agent: string | null = null, pr: string | null = null): Task => ({
  id: `id-${key}`, key, title: `Task ${key}`, description: "", role: "coder", status, assigned_agent_id: agent, attempts: 1, error: null, branch: `task/${key}`, pr_id: pr,
  generation: 0, depends_on: [], started_at: 1, finished_at: null,
});
const pr = (id: string, status: PullRequest["status"], number = 1): PullRequest => ({
  id, mission_id: "m", task_id: "x", number, branch: "b", base: "main", title: "T", body: "", status, additions: 1, deletions: 0, files: [], verdict: null,
  merge_commit: null, author_agent_id: null, created_at: 1, merged_at: null,
});
const approval = (agent: string, tool: string): Approval => ({ id: `a-${agent}`, run_id: "r", agent_id: agent, tool, input: {}, status: "pending", requested_at: 1, decided_at: null, reason: "" });
const members: TeamMember[] = [
  { id: "1", agent_id: "pm", agent_name: "Planner", avatar_color: "color-a", role: "manager", capabilities: [], position: 0 },
  { id: "2", agent_id: "c1", agent_name: "Coder", avatar_color: "color-b", role: "coder", capabilities: [], position: 1 },
  { id: "3", agent_id: "rv", agent_name: "Reviewer", avatar_color: "color-c", role: "reviewer", capabilities: [], position: 2 },
];
const states = (s: ReturnType<typeof deriveStations>) => Object.fromEntries(s.map((x) => [x.agentId, x.state]));

describe("derivePhase", () => {
  it("follows plan → build → review → merge → done", () => {
    expect(derivePhase(mission("planning"), [], [], [])).toBe("plan");
    expect(derivePhase(mission("awaiting_plan_approval"), [], [], [])).toBe("plan");
    expect(derivePhase(mission("running"), [task("t1", "running", "c1")], [], [])).toBe("build");
    expect(derivePhase(mission("running"), [task("t1", "running", "c1")], [pr("p", "open")], [])).toBe("review");
    expect(derivePhase(mission("running"), [task("t1", "running", "c1")], [pr("p", "approved")], [approval("c1", "merge_pr")])).toBe("merge");
    expect(derivePhase(mission("completed"), [], [], [])).toBe("done");
    expect(derivePhase(mission("paused"), [task("t1", "pending")], [], [])).toBe("idle");
  });
});

describe("deriveStations", () => {
  it("marks planning as the manager thinking and a coder at work as writing", () => {
    expect(states(deriveStations(members, mission("planning"), [], [], [], {}))).toEqual({ pm: "thinking", c1: "idle", rv: "idle" });
    const s = deriveStations(members, mission("running"), [task("t1", "running", "c1", "p1")], [pr("p1", "open", 7)], [], { c1: "a\nb\nc" });
    expect(states(s)).toEqual({ pm: "idle", c1: "writing", rv: "thinking" });
    const coder = s.find((x) => x.agentId === "c1");
    expect(coder).toMatchObject({ taskTitle: "Task t1", branch: "task/t1", prNumber: 7, lines: ["a", "b", "c"] });
  });
  it("shows needs-human for a pending approval and while the owner must decide the plan", () => {
    expect(states(deriveStations(members, mission("running"), [], [], [approval("c1", "merge_pr")], {})).c1).toBe("needs_human");
    expect(states(deriveStations(members, mission("awaiting_plan_approval"), [], [], [], {})).pm).toBe("needs_human");
    expect(states(deriveStations(members, mission("awaiting_clarification"), [], [], [], {})).pm).toBe("needs_human");
  });
  it("everyone is done when the mission completed, and only the last 8 lines are kept", () => {
    expect(Object.values(states(deriveStations(members, mission("completed"), [], [], [], {})))).toEqual(["done", "done", "done"]);
    const long = Array.from({ length: 20 }, (_, i) => `l${i}`).join("\n");
    expect(deriveStations(members, mission("running"), [], [], [], { c1: long })[1]?.lines).toHaveLength(8);
  });
});

describe("liveTextByAgent", () => {
  it("returns the newest text of each agent for one run only", () => {
    const m = { a: { agentId: "c1", runId: "r", text: "old" }, b: { agentId: "c1", runId: "r", text: "new" }, c: { agentId: "c1", runId: "other", text: "x" } };
    expect(liveTextByAgent(m, "r")).toEqual({ c1: "new" });
    expect(liveTextByAgent(m, null)).toEqual({});
  });
});
