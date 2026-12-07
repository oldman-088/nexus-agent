import { describe, expect, it } from "vitest";
import { BLANK_SPEC } from "./components/AgentForm";
import { AGENT_TEMPLATES, TEMPLATE_IDS, applyTemplate, mergeCatalog } from "./templates";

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

describe("template catalog", () => {
  it("falls back to the built-in templates and profiles when the backend sent nothing", () => {
    const c = mergeCatalog(undefined);
    expect(c.templates.coder).toEqual(AGENT_TEMPLATES.coder);
    expect(c.profiles.map((p) => p.id)).toEqual(["software", "research", "analysis", "automation", "frontend", "backend", "osint", "cybersecurity", "design", "qa", "devops", "writing", "architecture"]);
    for (const p of c.profiles) expect([p.manager, p.worker, p.reviewer].every((id) => id in c.templates)).toBe(true);
  });

  it("keeps the browser's built-in catalog in step with the backend's specialists", () => {
    expect(TEMPLATE_IDS).toEqual(expect.arrayContaining(["architect", "frontend", "backend", "osint", "security", "designer", "qa", "devops"]));
  });

  it("lets the backend override tools, limits and colour, and ignores templates it has no text for", () => {
    const c = mergeCatalog({
      templates: [
        { id: "writer", color: "blue", tools: ["file_write", "file_read"], limits: { max_steps: 5 } },
        { id: "unknown-role", color: "green", tools: [], limits: {} },
      ],
      team_profiles: [{ id: "x", manager: "manager", worker: "writer", reviewer: "reviewer", worker_role: "writer" }],
    });
    expect(c.templates.writer.tools).toEqual(["file_write", "file_read"]);
    expect(c.templates.coder).toEqual(AGENT_TEMPLATES.coder);
    expect(Object.keys(c.templates)).not.toContain("unknown-role");
    expect(c.profiles.map((p) => p.id)).toEqual(["x"]);
  });
});
