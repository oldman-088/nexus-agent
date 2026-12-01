import { describe, expect, it } from "vitest";
import { autoAssign, readiness } from "./readiness";

const row = (agent_id: string, role: string) => ({ agent_id, role, capabilities: "" });

describe("autoAssign", () => {
  it("adds manager, worker and reviewer to an empty team, in that order", () => {
    const out = autoAssign([], ["a", "b", "c", "d"]);
    expect(out.map((r) => [r.agent_id, r.role])).toEqual([["a", "manager"], ["b", "coder"], ["c", "reviewer"]]);
    expect(readiness(out).ok).toBe(true);
  });

  it("only adds what is missing and never changes members", () => {
    const out = autoAssign([row("m", "manager"), row("w", "writer")], ["a", "b"]);
    expect(out.map((r) => r.role)).toEqual(["manager", "writer", "reviewer"]);
    expect(out[0]).toEqual(row("m", "manager"));
  });

  it("stops when no agent is left and adds nothing to a complete team", () => {
    expect(autoAssign([], ["a"]).map((r) => r.role)).toEqual(["manager"]);
    const full = [row("m", "manager"), row("w", "coder"), row("r", "reviewer")];
    expect(autoAssign(full, ["x"])).toEqual(full);
  });
});
