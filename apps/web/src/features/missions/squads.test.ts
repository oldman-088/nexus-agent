import { describe, expect, it } from "vitest";
import { SquadsSchema } from "./SquadsTab";

const person = { agent_id: "a", name: "Lead", specialization: "", skills: [] };

describe("squads view", () => {
  it("accepts a squad with directives, a support request and a report", () => {
    const d = SquadsSchema.parse({
      squads: [{ leader: person, members: [{ ...person, role: "coder", tasks: [{ id: "t", key: "p1", title: "x", status: "failed" }] }], directives: [{ task_key: "p1", text: "go" }], support_requests: [{ task_key: "p1", text: "help" }], stuck: [{ task_key: "p1", status: "failed", attempts: 2 }], report: "done" }],
    });
    expect(d.squads[0]?.report).toBe("done");
  });
  it("accepts a squad that has not reported yet", () => {
    const d = SquadsSchema.parse({ squads: [{ leader: person, members: [], directives: [], support_requests: [], stuck: [] }] });
    expect(d.squads[0]?.report).toBeUndefined();
  });
});
