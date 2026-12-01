import type { QueryClient } from "@tanstack/react-query";
import { keys } from "../backend/api/queries";
import { tkeys } from "../backend/api/teamQueries";
import type { EventWire } from "../backend/api/schemas";
import { useLiveOutput } from "../workspace/output";
import { queueChunk, useLiveStreams } from "../chat/store/streams";

const TERMINAL = new Set(["run.completed", "run.failed", "run.cancelled", "run.paused", "run.resumed"]);

function appendToRunEvents(qc: QueryClient, runId: string, ev: EventWire): void {
  qc.setQueryData<EventWire[]>(keys.runEvents(runId), (old) => {
    if (!old) return old; // not loaded: the timeline fetches the full list when opened
    if (ev.seq !== null && old.some((e) => e.seq === ev.seq)) return old;
    return [...old, ev];
  });
}

const MISSION_PREFIXES = [["missions"], ["mission"], ["prs"], ["pr"], ["messages"], ["org-map"], ["approvals"]] as const;
const pendingInvalidations = new Map<QueryClient, ReturnType<typeof setTimeout>>();

/** Mission events arrive in bursts; refetch once per 150 ms instead of once per event. */
function invalidateMission(qc: QueryClient): void {
  if (pendingInvalidations.has(qc)) return;
  pendingInvalidations.set(
    qc,
    setTimeout(() => {
      pendingInvalidations.delete(qc);
      for (const k of MISSION_PREFIXES) void qc.invalidateQueries({ queryKey: [...k] });
      void qc.invalidateQueries({ queryKey: keys.dashboard });
    }, 150),
  );
}

/** Each event updates only the queries it affects. High-frequency stream chunks never enter the query cache. */
export function applyBackendEvent(qc: QueryClient, ev: EventWire): void {
  const type = ev.event_type;
  const runId = ev.run_id;
  if (type === "agent.stream" && runId && ev.agent_id) {
    const p = ev.payload as { message_id: string; offset: number; text: string };
    queueChunk(ev.agent_id, runId, p.message_id, p.offset, p.text);
    return;
  }
  if (type === "sandbox.output" && runId) {
    useLiveOutput.getState().append(runId, String(ev.payload.text ?? ""));
    return;
  }
  if (runId) appendToRunEvents(qc, runId, ev);
  if (type === "workspace.updated" || type === "artifact.created") {
    // the finished command is now in the stored transcript
    if (runId && ev.payload.reason !== "todos") useLiveOutput.getState().clear(runId);
    void qc.invalidateQueries({ queryKey: ["workspace", runId] });
    void qc.invalidateQueries({ queryKey: ["workspaces"] });
    return;
  }
  if (type === "notification.created") {
    void qc.invalidateQueries({ queryKey: ["platform"] });
    return;
  }
  if (type.startsWith("emergency_stop.")) {
    void qc.invalidateQueries({ queryKey: tkeys.emergency });
    invalidateMission(qc);
    return;
  }
  if (ev.source_runtime === "langgraph") {
    for (const k of [["workflow-run"], ["approvals"], ["runs"]]) void qc.invalidateQueries({ queryKey: k });
    if (runId) void qc.invalidateQueries({ queryKey: keys.run(runId) });
    void qc.invalidateQueries({ queryKey: keys.dashboard });
    return;
  }
  if (ev.source_runtime === "software_team" || type === "message.sent") {
    invalidateMission(qc);
    if (type === "run.completed" || type === "run.failed" || type === "run.cancelled") useLiveStreams.getState().clearRun(runId ?? "");
    return;
  }

  if (type === "run.created") {
    void qc.invalidateQueries({ queryKey: ["conversations"] });
    void qc.invalidateQueries({ queryKey: ["conversation"] });
    void qc.invalidateQueries({ queryKey: ["runs"] });
    void qc.invalidateQueries({ queryKey: keys.dashboard });
  } else if (TERMINAL.has(type) && runId) {
    if (type !== "run.resumed" && type !== "run.paused") useLiveStreams.getState().clearRun(runId);
    void qc.invalidateQueries({ queryKey: ["conversation"] });
    void qc.invalidateQueries({ queryKey: keys.run(runId) });
    void qc.invalidateQueries({ queryKey: ["runs"] });
    void qc.invalidateQueries({ queryKey: keys.dashboard });
  } else if (type.startsWith("approval.")) {
    void qc.invalidateQueries({ queryKey: ["approvals"] });
    void qc.invalidateQueries({ queryKey: keys.dashboard });
    if (runId) void qc.invalidateQueries({ queryKey: keys.run(runId) });
    void qc.invalidateQueries({ queryKey: ["conversation"] });
  } else if (type === "agent.message") {
    void qc.invalidateQueries({ queryKey: ["conversation"] });
  } else if (type.startsWith("browser.") || type === "connection.state_changed") {
    void qc.invalidateQueries({ queryKey: ["connection"] });
    void qc.invalidateQueries({ queryKey: keys.bridgeTabs });
  }
}
