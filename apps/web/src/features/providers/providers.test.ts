import { describe, expect, it } from "vitest";
import { ProviderSchema, STATE_TONE } from "./ProvidersPage";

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
});
