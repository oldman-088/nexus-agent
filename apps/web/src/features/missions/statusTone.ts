import type { Tone } from "@/components/ui/Badge";
import type { MissionStatus, Task } from "../backend/api/teamSchemas";

export const MISSION_TONE: Record<MissionStatus, Tone> = {
  planning: "info",
  awaiting_clarification: "warning",
  awaiting_plan_approval: "warning",
  running: "accent",
  paused: "warning",
  aggregating: "info",
  completed: "success",
  failed: "danger",
  cancelled: "neutral",
};

export const TASK_TONE: Record<Task["status"], Tone> = { pending: "neutral", running: "accent", completed: "success", failed: "danger", replaced: "neutral", cancelled: "neutral" };
export const ACTIVE_MISSION = new Set<MissionStatus>(["planning", "awaiting_clarification", "awaiting_plan_approval", "running", "paused", "aggregating"]);
