import { describe, expect, it } from "vitest";
import { ProviderSchema, STATE_TONE, ageLabel } from "./ProvidersPage";

const row = {
  id: "c1", name: "Ollama", kind: "local", group: "local", provider: "local", model: "llama", enabled: true, state: "untested", detail: null,
  last_check_at: null, last_ok_at: null, latency_ms: null, agents: [], fallback_for: [], alternatives: [], worked: { successes: 0, last_success_at: null },
};

describe("provider status", () => {
  it("accepts what the backend sends, including a connection that was never checked", () => {
    expect(ProviderSchema.parse(row).state).toBe("untested");
  });
  it("shows a connection that was never tested as neutral, never as connected", () => {
    expect(STATE_TONE.untested).toBe("neutral");
    expect(STATE_TONE.connected).toBe("success");
    expect(STATE_TONE.offline).toBe("danger");
  });
  it("keeps reachable and worked as separate facts", () => {
    const p = ProviderSchema.parse({ ...row, state: "connected", worked: { successes: 0, last_success_at: null } });
    expect(p.state).toBe("connected");
    expect(p.worked.successes).toBe(0);
  });
  it("never calls a simulator's answers real work, and says how old a check is", () => {
    const p = ProviderSchema.parse({ ...row, is_mock: true, simulated: { successes: 4, last_success_at: 1 }, last_check_age_s: 4000, stale: true });
    expect(p.worked.successes).toBe(0);
    expect(p.simulated.successes).toBe(4);
    expect(ageLabel(45, "never")).toBe("45s");
    expect(ageLabel(4000, "never")).toBe("67m");
    expect(ageLabel(null, "never")).toBe("never");
    expect(ProviderSchema.parse(row).stale).toBe(true); // an older backend that sends nothing: treated as stale, not fresh
  });
});
