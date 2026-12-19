import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "@/i18n";
import { MissionsPage } from "./MissionsPage";

const mutate = vi.fn();
vi.mock("../backend/api/teamQueries", () => ({
  useMissions: () => ({ data: [], isPending: false, isError: false }),
  useTeams: () => ({ data: [{ id: "team_1", name: "Team", members: [] }] }),
  useCreateMission: () => ({ mutate, isPending: false }),
  useCapacity: () => ({ data: { profile_mb: 800, available_mb: 3000, safe: 2, max_workers: 50 } }),
}));
vi.mock("../backend/store/session", () => ({ useSession: () => true }));
vi.mock("../teams/readiness", () => ({ readiness: () => ({ ok: true }) }));

function start(checks: string): unknown {
  render(
    <MemoryRouter>
      <MissionsPage />
    </MemoryRouter>,
  );
  fireEvent.click(screen.getByTestId("new-mission"));
  fireEvent.change(screen.getByTestId("mission-title"), { target: { value: "T" } });
  fireEvent.change(screen.getByTestId("mission-objective"), { target: { value: "O" } });
  fireEvent.change(screen.getByTestId("mission-checks"), { target: { value: checks } });
  fireEvent.submit(screen.getByTestId("mission-form"));
  return mutate.mock.calls[0]![0];
}

describe("required checks of a new mission", () => {
  beforeEach(async () => {
    mutate.mockReset();
    await i18n.changeLanguage("en");
  });
  afterEach(cleanup);

  it("are sent one command per line, spaces kept", () => {
    expect(start(" python -m unittest \n\n python check.py ")).toMatchObject({ required_checks: ["python -m unittest", "python check.py"] });
  });

  it("are left out when the field is empty", () => {
    expect(start("  \n ")).not.toHaveProperty("required_checks");
  });
});
