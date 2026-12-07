import { describe, expect, it } from "vitest";
import type { Task, TeamMember } from "../backend/api/teamSchemas";
import { timelineRows, timelineTotals } from "./timeline";

const task = (o: Partial<Task>): Task => ({ id: "i", key: "t1", title: "T", description: "", role: "x", status: "pending", assigned_agent_id: null, attempts: 0, error: null, branch: null, pr_id: null, generation: 0, depends_on: [], started_at: null, finished_at: null, ...o });
const members = [{ id: "m", agent_id: "a1", agent_name: "Dev A", avatar_color: "x", role: "coder", capabilities: [], position: 0 }] as TeamMember[];

describe("timeline", () => {
  it("uses only real records: a running task counts up to now, a finished one is fixed, an unstarted one has no time", () => {
    const rows = timelineRows(
      [task({ id: "1", status: "running", assigned_agent_id: "a1", started_at: 100 }), task({ id: "2", status: "completed", started_at: 100, finished_at: 107 }), task({ id: "3" }), task({ id: "4", status: "replaced" })],
      members,
      130,
    );
    expect(rows.map((r) => r.seconds)).toEqual([30, 7, null]);
    expect(rows[0]?.worker).toBe("Dev A");
    expect(timelineTotals(rows)).toEqual({ total: 3, done: 1, running: 1, failed: 0 });
  });
});

describe("timeline states", () => {
  it("uses the backend's finer state and falls back to the stored status for older servers", () => {
    const rows = timelineRows([task({ id: "1", state: "waiting_dependency" }), task({ id: "2", state: "retrying" }), task({ id: "3" })], members, 0);
    expect(rows.map((r) => r.state)).toEqual(["waiting_dependency", "retrying", "pending"]);
  });
});
