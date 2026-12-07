import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "@/i18n";

const state = vi.hoisted(() => ({ detail: null as unknown, approvals: [] as unknown[] }));

vi.mock("../backend/api/teamQueries", async (orig) => ({
  ...(await orig<typeof import("../backend/api/teamQueries")>()),
  useMission: () => ({ data: state.detail }),
}));
vi.mock("../backend/api/queries", async (orig) => ({
  ...(await orig<typeof import("../backend/api/queries")>()),
  useAgents: () => ({ data: [{ id: "a1", name: "Dev A" }] }),
  useApprovals: () => ({ data: state.approvals }),
  useDecide: () => ({ mutate: vi.fn(), isPending: false }),
}));

import { MissionBlock } from "./components/MissionBlock";

const mission = (over: Record<string, unknown>) => ({
  id: "m1", team_id: "t", title: "Greeter", objective: "o", status: "running", auto_approve_plan: false, limits: {}, plan_warnings: [], plan_revision: 1,
  clarification: null, run_id: "run1", summary: null, error: null, repo_path: "", pause_reason: null, replans: 0, created_at: 1, started_at: 1, finished_at: null,
  formation: "auto", formed: { workers: [{ agent_id: "a1", name: "Dev A", role: "backend" }], missing: [{ role: "cybersecurity" }] }, ...over,
});
const task = (over: Record<string, unknown>) => ({
  id: "k1", key: "t1", title: "Write the API", description: "", role: "backend", status: "running", assigned_agent_id: "a1", attempts: 1, error: null,
  branch: null, pr_id: null, generation: 0, depends_on: [], started_at: 1, finished_at: null, ...over,
});

function show() {
  const qc = new QueryClient();
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>
        <MissionBlock missionId="m1" />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("MissionBlock (the manager chat's view of a mission)", () => {
  beforeEach(async () => {
    await i18n.changeLanguage("en");
    state.approvals = [];
  });

  it("shows the formed team, what the workers do, retries and missing specializations", () => {
    state.detail = {
      mission: mission({}),
      team: null,
      tasks: [task({}), task({ id: "k2", key: "t2", title: "Retried", attempts: 2, status: "failed", error: { code: "NO_WORKER", message: "x" } }), task({ id: "k3", status: "replaced" })],
      pull_requests: [],
      live: true,
    };
    show();
    expect(screen.getByTestId("mission-team").textContent).toContain("Dev A");
    expect(screen.getByTestId("mission-missing").textContent).toContain("cybersecurity");
    const list = screen.getByTestId("mission-tasks");
    expect(list.textContent).toContain("Write the API");
    expect(list.textContent).toContain("attempt 2");
    expect(list.textContent).toContain("NO_WORKER");
    expect(list.querySelectorAll("li")).toHaveLength(2); // the replaced task is not shown
  });

  it("offers the merge approval of this mission's run only, and shows the final report when done", () => {
    state.approvals = [
      { id: "ap1", run_id: "run1", agent_id: "a1", tool: "merge_pr", input: { title: "Add greeter" }, status: "pending", requested_at: 1, decided_at: null, reason: "" },
      { id: "ap2", run_id: "other", agent_id: "a1", tool: "merge_pr", input: { title: "Not mine" }, status: "pending", requested_at: 1, decided_at: null, reason: "" },
    ];
    state.detail = { mission: mission({ status: "completed", summary: "All done." }), team: null, tasks: [task({ status: "completed" })], pull_requests: [], live: false };
    show();
    expect(screen.getAllByTestId("mission-merge-approval")).toHaveLength(1);
    expect(screen.getByTestId("mission-merge-approval").textContent).toContain("Add greeter");
    expect(screen.getByTestId("mission-final").textContent).toContain("All done.");
  });
});
