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
});
