import { cleanup, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import i18n from "@/i18n";
import type { Recovery, Task } from "../backend/api/teamSchemas";
import { RecoveryPanel } from "./RecoveryPanel";

const record = (over: Partial<Recovery>): Recovery => ({
  id: "r1", operation_id: "op1", task_id: "t1", state: "waiting", decision: "still_running", checks: 2, max_checks: 8,
  next_check_at: 1_800_000_000, last_checked_at: 1, ...over,
});
const tasks = [{ id: "t1", title: "Write the core module" } as Task];
const show = (records: Recovery[]) => render(<MemoryRouter><RecoveryPanel records={records} tasks={tasks} /></MemoryRouter>);

describe("the recovery panel of a mission", () => {
  afterEach(cleanup);
  beforeEach(async () => {
    await i18n.changeLanguage("en");
  });

  it("is absent when nothing was ever in doubt", () => {
    show([]);
    expect(screen.queryByTestId("recovery-panel")).toBeNull();
  });

  it("says which task waits, what was found and how many checks are left", () => {
    show([record({})]);
    expect(screen.getByText("Write the core module")).toBeTruthy();
    expect(screen.getByText("Still running at the provider")).toBeTruthy();
    expect(screen.getByText("Checks: 2 of 8")).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("asks the owner only when NEXUS cannot find out", () => {
    show([record({ state: "needs_intervention", decision: "cannot_be_checked", next_check_at: null })]);
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.getByRole("link", { name: /external operations/i }).getAttribute("href")).toBe("/operations");
  });
});
