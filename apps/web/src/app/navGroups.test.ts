import { describe, expect, it } from "vitest";
import { NAV_GROUPS, groupOf } from "./navGroups";

const BEFORE = ["/", "/agents", "/teams", "/missions", "/bridge", "/pull-requests", "/workflows", "/workspaces", "/dashboard", "/runs", "/approvals", "/knowledge", "/memory", "/mcp", "/schedules", "/observability", "/audit", "/connections", "/providers", "/operations", "/org-map", "/settings"];

describe("navigation groups", () => {
  it("keeps every route that existed, once, and has the seven groups", () => {
    const all = NAV_GROUPS.flatMap((g) => g.items.map((i) => i.to));
    expect([...all].sort()).toEqual([...BEFORE].sort());
    expect(NAV_GROUPS.map((g) => g.id)).toEqual(["command", "organization", "work", "monitoring", "connections", "knowledge", "system"]);
  });
  it("finds the group of the current page, including detail pages", () => {
    expect(groupOf("/")).toBe("command");
    expect(groupOf("/missions/m_1")).toBe("work");
    expect(groupOf("/runs/r_1")).toBe("monitoring");
    expect(groupOf("/nowhere")).toBeNull();
  });
});
