import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "@/i18n";
import type { Mission } from "../backend/api/teamSchemas";
import { MissionControls } from "./MissionControls";
import { MissionsPage } from "./MissionsPage";

const create = vi.fn();
const act = vi.fn();
vi.mock("../backend/api/teamQueries", () => ({
  useMissions: () => ({ data: [], isPending: false, isError: false }),
  useTeams: () => ({ data: [{ id: "team_1", name: "Team", members: [] }] }),
  useCreateMission: () => ({ mutate: create, isPending: false }),
  useMissionAction: () => ({ mutate: act, isPending: false }),
  useCapacity: () => ({ data: { profile_mb: 800, available_mb: 3000, safe: 2, max_workers: 50 } }),
  useExportMission: () => ({ mutate: vi.fn(), isPending: false }),
}));
vi.mock("../backend/store/session", () => ({ useSession: () => true }));
vi.mock("../teams/readiness", () => ({ readiness: () => ({ ok: true }) }));

const mission = (extra: Partial<Mission>): Mission =>
  ({ id: "m1", status: "awaiting_plan_approval", plan_revision: 1, plan_warnings: [], error: null, pause_reason: null, clarification: null, ...extra }) as unknown as Mission;

describe("importing an existing project", () => {
  beforeEach(async () => {
    create.mockReset();
    act.mockReset();
    await i18n.changeLanguage("en");
  });
  afterEach(cleanup);

  it("sends the folder only when one is typed", () => {
    render(<MemoryRouter><MissionsPage /></MemoryRouter>);
    fireEvent.click(screen.getByTestId("new-mission"));
    fireEvent.change(screen.getByTestId("mission-title"), { target: { value: "T" } });
    fireEvent.change(screen.getByTestId("mission-objective"), { target: { value: "O" } });
    fireEvent.submit(screen.getByTestId("mission-form"));
    expect(create.mock.calls[0]![0]).not.toHaveProperty("import_path");
    fireEvent.change(screen.getByTestId("mission-import"), { target: { value: " /home/me/app " } });
    fireEvent.submit(screen.getByTestId("mission-form"));
    expect(create.mock.calls[1]![0]).toMatchObject({ import_path: "/home/me/app" });
  });

  it("will not approve the plan until the list of left-out files is acknowledged", () => {
    const import_ = { source: "/p", kind: "git", files: 2, excluded: [{ path: ".env", reason: "credentials or key file" }] };
    render(<MissionControls mission={mission({ import: import_ })} />);
    expect(screen.getByTestId("excluded-files").textContent).toContain(".env");
    const approve = screen.getByTestId("approve-plan") as HTMLButtonElement;
    expect(approve.disabled).toBe(true);
    fireEvent.click(screen.getByTestId("excluded-ack"));
    expect(approve.disabled).toBe(false);
    fireEvent.click(approve);
    expect(act.mock.calls[0]![0]).toMatchObject({ action: "approve-plan", acknowledge: true });
  });

  it("approves at once when nothing was left out", () => {
    render(<MissionControls mission={mission({ import: null })} />);
    expect(screen.queryByTestId("excluded-files")).toBeNull();
    fireEvent.click(screen.getByTestId("approve-plan"));
    expect(act.mock.calls[0]![0]).toMatchObject({ action: "approve-plan", acknowledge: false });
  });

  it("sends the mode and the counts, and warns above the safe value", () => {
    render(<MemoryRouter><MissionsPage /></MemoryRouter>);
    fireEvent.click(screen.getByTestId("new-mission"));
    fireEvent.change(screen.getByTestId("mission-title"), { target: { value: "T" } });
    fireEvent.change(screen.getByTestId("mission-objective"), { target: { value: "O" } });
    fireEvent.change(screen.getByTestId("mission-workers"), { target: { value: "80" } });
    fireEvent.change(screen.getByTestId("mission-together"), { target: { value: "4" } });
    expect(screen.getByTestId("together-warning").textContent).toContain("2");
    fireEvent.submit(screen.getByTestId("mission-form"));
    expect(create.mock.calls[0]![0]).toMatchObject({ limits: { max_workers: 50, max_concurrency: 4 } });
    fireEvent.change(screen.getByTestId("mission-mode"), { target: { value: "sequential" } });
    fireEvent.submit(screen.getByTestId("mission-form"));
    expect(create.mock.calls[1]![0]).toMatchObject({ mode: "sequential" });
    expect(screen.queryByTestId("mission-workers")).toBeNull();
  });

  it("shows which tasks run together and which wait before the plan is approved", () => {
    const schedule = {
      mode: "parallel" as const, concurrency: 2, workers: 2, profile_mb: 800, safe_concurrency: 1,
      rounds: [{ together: [{ key: "a", title: "Api" }, { key: "b", title: "Ui" }], waiting: false }, { together: [{ key: "c", title: "Docs" }], waiting: true }],
      warnings: ["concurrency_above_safe"],
    };
    render(<MissionControls mission={mission({})} schedule={schedule} />);
    const box = screen.getByTestId("schedule").textContent ?? "";
    expect(box).toContain("Api, Ui");
    expect(box).toContain("Docs");
    expect(box).toContain("exhaust");
  });

  it("shows why a mission stopped after the integration re-plans were used up", () => {
    render(<MissionControls mission={mission({ status: "paused", pause_reason: "integration_failed", integration_failure: { report: "FAIL: parts do not fit", replans: 2 } })} />);
    expect(screen.getByTestId("pause-reason").textContent).toContain("do not work together");
    expect(screen.getByTestId("integration-failure").textContent).toContain("parts do not fit");
  });
});
