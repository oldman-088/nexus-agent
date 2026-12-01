import { describe, expect, it } from "vitest";
import { BLANK_SPEC } from "./components/AgentForm";
import { AGENT_TEMPLATES, TEMPLATE_IDS, applyTemplate } from "./templates";

const text = { role: "r", goal: "g", instructions: "i" };

describe("agent templates", () => {
  it("fills role, goal, instructions, colour and limits but keeps name and connection", () => {
    const base = { ...BLANK_SPEC, name: "Mine", connection_id: "c1" };
    const out = applyTemplate(base, AGENT_TEMPLATES.coder, text, ["python_exec", "shell"]);
    expect(out).toMatchObject({ name: "Mine", connection_id: "c1", role: "r", goal: "g", instructions: "i" });
    expect(out.avatar_color).toBe(AGENT_TEMPLATES.coder.color);
    expect(out.limits.max_steps).toBe(50);
    expect(out.limits.timeout_s).toBe(3600);
  });

  it("drops tools this installation does not have", () => {
    const out = applyTemplate(BLANK_SPEC, AGENT_TEMPLATES.coder, text, ["shell"]);
    expect(out.tools).toEqual(["shell"]);
  });

  it("clears approvals of the previous choice", () => {
    const out = applyTemplate({ ...BLANK_SPEC, tools: ["x"], approval_tools: ["x"] }, AGENT_TEMPLATES.writer, text, ["file_write"]);
    expect(out.approval_tools).toEqual([]);
  });

  it("has a template for every id", () => {
    for (const id of TEMPLATE_IDS) expect(AGENT_TEMPLATES[id].id).toBe(id);
  });
});
