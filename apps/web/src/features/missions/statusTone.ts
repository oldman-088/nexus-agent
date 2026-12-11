import type { Tone } from "@/components/ui/Badge";
import type { MissionStatus, Task } from "../backend/api/teamSchemas";

export const MISSION_TONE: Record<MissionStatus, Tone> = {
  planning: "info",
  awaiting_clarification: "warning",
  awaiting_plan_approval: "warning",
  running: "accent",
  running_with_blocked_tasks: "warning",
  recovering: "info",
  needs_intervention: "warning",
  paused: "warning",
  aggregating: "info",
  completed: "success",
  completed_with_warnings: "warning",
  failed: "danger",
  cancelled: "neutral",
};

export const TASK_TONE: Record<Task["status"], Tone> = { pending: "neutral", running: "accent", unresolved: "warning", completed: "success", failed: "danger", replaced: "neutral", cancelled: "neutral" };
/** What a pending task is really doing; every other state uses its stored status. */
export const TASK_STATE_TONE: Record<string, Tone> = { ready: "info", waiting_dependency: "neutral", blocked: "warning", retrying: "warning" };
export const ACTIVE_MISSION = new Set<MissionStatus>(["planning", "awaiting_clarification", "awaiting_plan_approval", "running", "running_with_blocked_tasks", "recovering", "needs_intervention", "paused", "aggregating"]);
/** The mission is over and its work was delivered. */
export const SUCCEEDED = new Set<MissionStatus>(["completed", "completed_with_warnings"]);
