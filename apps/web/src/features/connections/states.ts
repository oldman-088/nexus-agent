import type { TabState } from "@/features/bridge/api/schemas";

/** States in which the tab's queue is paused until the owner presses Resume. */
export const BLOCKED: ReadonlySet<TabState> = new Set(["WAITING_FOR_USER", "RATE_LIMITED", "SESSION_EXPIRED"]);
