import { describe, expect, it } from "vitest";
import { coalesceDeltas } from "../src/core/bridgeClient";

const d = (request_id: string, offset: number, text: string): string => JSON.stringify({ type: "delta", request_id, offset, text });

describe("coalesceDeltas", () => {
  it("folds consecutive appends into one delta", () => {
    const out = coalesceDeltas([d("r", 0, "ab"), d("r", 2, "cd"), d("r", 4, "ef")]);
    expect(out.map((m) => JSON.parse(m))).toEqual([{ type: "delta", request_id: "r", offset: 0, text: "abcdef" }]);
  });

  it("applies a rewrite of earlier text", () => {
    const out = coalesceDeltas([d("r", 0, "hello world"), d("r", 0, "FINAL: ok")]);
    expect(out.map((m) => JSON.parse(m))).toEqual([{ type: "delta", request_id: "r", offset: 0, text: "FINAL: ok" }]);
  });

  it("keeps other messages and their order, and does not merge across requests", () => {
    const result = JSON.stringify({ type: "result", request_id: "r", ok: true, content: "x" });
    const out = coalesceDeltas([d("r", 0, "a"), d("r", 1, "b"), result, d("s", 0, "z")]);
    expect(out).toHaveLength(3);
    expect(JSON.parse(out[0] as string).text).toBe("ab");
    expect(out[1]).toBe(result);
    expect(JSON.parse(out[2] as string).request_id).toBe("s");
  });

  it("does not merge a delta that leaves a gap", () => {
    expect(coalesceDeltas([d("r", 0, "ab"), d("r", 5, "cd")])).toHaveLength(2);
  });
});
