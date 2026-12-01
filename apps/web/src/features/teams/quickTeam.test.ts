import { describe, expect, it } from "vitest";
import { MAX_QUICK, MIN_QUICK, clampCount, planQuickTeam } from "./quickTeam";

const labels = { manager: "Manager", reviewer: "Reviewer", coder: "Worker" };

describe("quick team plan", () => {
  it("makes one manager, one reviewer and the rest workers", () => {
    const plan = planQuickTeam("Dev", 10, labels);
    expect(plan).toHaveLength(10);
    expect(plan.filter((m) => m.role === "manager")).toHaveLength(1);
    expect(plan.filter((m) => m.role === "reviewer")).toHaveLength(1);
    expect(plan.filter((m) => m.role === "coder")).toHaveLength(8);
    expect(plan[0]?.role).toBe("manager");
  });

  it("gives every agent and every profile a distinct name within the bridge limit", () => {
    const plan = planQuickTeam("A very long team name that keeps going and going", MAX_QUICK, labels);
    expect(new Set(plan.map((m) => m.name)).size).toBe(plan.length);
    expect(new Set(plan.map((m) => m.profileName)).size).toBe(plan.length);
    for (const m of plan) expect(m.profileName.length).toBeLessThanOrEqual(40);
  });

  it("keeps the size between the minimum and the maximum", () => {
    expect(clampCount(0)).toBe(MIN_QUICK);
    expect(clampCount(99)).toBe(MAX_QUICK);
    expect(clampCount(Number.NaN)).toBe(MIN_QUICK);
    expect(clampCount(10.7)).toBe(10);
    expect(planQuickTeam("T", 1, labels)).toHaveLength(MIN_QUICK);
  });
});
