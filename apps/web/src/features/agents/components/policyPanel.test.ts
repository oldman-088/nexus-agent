import { describe, expect, it } from "vitest";
import { type Policy, editsOf, settingsOf } from "./PolicyPanel";

const CLASSES = ["provider", "quality", "unknown"];
const policy = (permissions: Record<string, unknown>, retry_policy: Record<string, unknown>): Policy => ({
  agent_id: "a", requested: { permissions, retry_policy }, all_actions: ["task.execute", "pr.open"], risks: ["low", "medium", "high"],
  retry_classes: CLASSES, tools: [], teams: [], note: "",
});

describe("agent policy editor", () => {
  it("round-trips what the backend stored, and stores nothing for an untouched agent", () => {
    expect(settingsOf(editsOf(policy({}, {})), CLASSES)).toEqual({ permissions: {}, retry_policy: {} });
    const stored = { deny: ["pr.open"], max_tool_risk: "low", deny_tools: ["http_get"] };
    const retry = { max_retries: 1, retry_on: ["provider"], backoff_s: 5, use_fallback: false };
    expect(settingsOf(editsOf(policy(stored, retry)), CLASSES)).toEqual({ permissions: stored, retry_policy: retry });
  });
  it("can only narrow: it never writes an allow list", () => {
    const e = { ...editsOf(policy({}, {})), deny: ["pr.open"], maxToolRisk: "medium" };
    expect(Object.keys(settingsOf(e, CLASSES).permissions).sort()).toEqual(["deny", "max_tool_risk"]);
  });
  it("ignores nonsense numbers and clamps negatives", () => {
    const e = { ...editsOf(policy({}, {})), maxRetries: "-3", backoffS: "abc" };
    expect(settingsOf(e, CLASSES).retry_policy).toEqual({ max_retries: 0 });
  });
});

describe("the agent schema", () => {
  it("keeps the retry policy, so saving through the form no longer erases it", async () => {
    const { AgentSpecSchema } = await import("@/features/backend/api/schemas");
    const spec = AgentSpecSchema.parse({
      name: "A", description: "", role: "", specialization: "", skills: [], responsibilities: "", goal: "", instructions: "",
      runtime: "native", connection_id: null, model_settings: { model: null, max_tokens: null }, tools: [], tool_config: {},
      approval_tools: [], limits: { max_steps: 1, timeout_s: 1, max_tool_calls: 1 }, permissions: {}, avatar_color: "token",
      retry_policy: { max_retries: 1 },
    });
    expect(spec.retry_policy).toEqual({ max_retries: 1 });
  });
});
