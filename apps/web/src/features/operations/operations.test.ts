import { describe, expect, it } from "vitest";
import { MIN_NOTE, MIN_REPLAY_NOTE, OperationSchema, noteIsEnough, statusOf } from "./OperationsPage";

const base = {
  id: "x", key: "model:m:p", kind: "model_call", target: "c", agent_id: null, run_id: null, mission_id: null, task_id: null,
  status: "unknown", idempotency: "none", attempts: 2, settled: false, error: null, history: [], resolved_by: null,
  created_at: 1, updated_at: 2,
};

describe("external operations", () => {
  it("accepts an older backend row that has no key list or epoch", () => {
    const op = OperationSchema.parse(base);
    expect(op.transport_keys).toEqual([]);
    expect(op.result_recorded).toBe(false);
  });
  it("tells the five states apart and never shows an unknown outcome as a plain failure", () => {
    expect(statusOf({ status: "unknown", resolved_by: null })).toEqual({ tone: "warning", key: "unknown" });
    expect(statusOf({ status: "failed", resolved_by: null }).key).toBe("failed");
    expect(statusOf({ status: "failed", resolved_by: "u" }).key).toBe("failedByOwner");
    expect(statusOf({ status: "succeeded", resolved_by: "u" }).key).toBe("succeededByOwner");
    expect(statusOf({ status: "replay", resolved_by: "u" }).key).toBe("replayAuthorized");
    expect(statusOf({ status: "started", resolved_by: null }).key).toBe("started");
  });
  it("asks for a longer note before a replay than before a confirmation", () => {
    expect(noteIsEnough("", "succeeded", false)).toBe(true); // a harmless operation needs no note
    expect(noteIsEnough("short", "succeeded", true)).toBe(false);
    expect(noteIsEnough("x".repeat(MIN_NOTE), "succeeded", true)).toBe(true);
    expect(noteIsEnough("x".repeat(MIN_REPLAY_NOTE - 1), "replay", false)).toBe(false);
    expect(noteIsEnough("x".repeat(MIN_REPLAY_NOTE), "replay", false)).toBe(true);
    expect(noteIsEnough("   a    b   ", "failed", true)).toBe(false); // spaces do not count
  });
});
