import { describe, expect, it } from "vitest";
import { dayKey, monthGrid } from "./calendar";

describe("month grid", () => {
  it("covers the month in whole weeks starting on the chosen day", () => {
    const grid = monthGrid(2026, 11, 6); // December 2026, weeks start on Saturday
    expect(grid.length % 7).toBe(0);
    expect(grid[0]?.getDay()).toBe(6);
    expect(grid.filter((d) => d.getMonth() === 11)).toHaveLength(31);
    expect(dayKey(grid[0] as Date)).toBe("2026-11-28");
  });
});
