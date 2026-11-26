import type { QueryClient } from "@tanstack/react-query";
import { keys } from "../backend/api/queries";
import type { EventWire } from "../backend/api/schemas";
import { queueChunk, useLiveStreams } from "../chat/store/streams";

const TERMINAL = new Set(["run.completed", "run.failed", "run.cancelled", "run.paused", "run.resumed"]);

function appendToRunEvents(qc: QueryClient, runId: string, ev: EventWire): void {
  qc.setQueryData<EventWire[]>(keys.runEvents(runId), (old) => {
    if (!old) return old; // not loaded: the timeline fetches the full list when opened
    if (ev.seq !== null && old.some((e) => e.seq === ev.seq)) return old;
    return [...old, ev];
  });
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
  if (runId) appendToRunEvents(qc, runId, ev);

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
