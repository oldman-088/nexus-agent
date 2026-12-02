import { describe, expect, it } from "vitest";
import { isNexusOwnPage } from "../src/main";

describe("NEXUS own pages", () => {
  it("are never treated as provider pages", () => {
    expect(isNexusOwnPage({ hostname: "127.0.0.1", port: "5173" })).toBe(true);
    expect(isNexusOwnPage({ hostname: "localhost", port: "4318" })).toBe(true);
  });
  it("leave providers and the mock page alone", () => {
    expect(isNexusOwnPage({ hostname: "arena.ai", port: "" })).toBe(false);
    expect(isNexusOwnPage({ hostname: "127.0.0.1", port: "4500" })).toBe(false);
  });
});
