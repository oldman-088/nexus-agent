import { describe, expect, it } from "vitest";
import { choiceOf } from "./connectionChoice";

describe("choiceOf", () => {
  it("maps the three ways to connect", () => {
    expect(choiceOf({ kind: "browser_session", config: {} })).toBe("arena");
    expect(choiceOf({ kind: "local", config: {} })).toBe("local");
    expect(choiceOf({ kind: "api", config: { provider: "anthropic" } })).toBe("claude");
  });

  it("leaves other connections out of the three", () => {
    expect(choiceOf({ kind: "api", config: { base_url: "https://x/v1" } })).toBeNull();
    expect(choiceOf({ kind: "custom", config: { engine: "demo" } })).toBeNull();
  });
});
