import type { TemplateId } from "../agents/templates";

export const MIN_QUICK = 3;
export const MAX_QUICK = 15; // the bridge keeps at most 16 browser profiles, one of which is the default

export interface PlannedMember {
  role: "manager" | "reviewer" | "coder";
  template: TemplateId;
  name: string;
  profileName: string;
}

export interface RoleLabels {
  manager: string;
  reviewer: string;
  coder: string;
}

/** The count is clamped to MIN_QUICK..MAX_QUICK. */
export function clampCount(n: number): number {
  return Math.min(MAX_QUICK, Math.max(MIN_QUICK, Math.floor(Number.isFinite(n) ? n : MIN_QUICK)));
}

/**
 * One manager, one reviewer and the rest workers. Every agent gets its own name and its own browser profile name
 * (the bridge allows 40 characters and refuses duplicates, so each profile name starts with its number).
 */
export function planQuickTeam(teamName: string, count: number, labels: RoleLabels): PlannedMember[] {
  const total = clampCount(count);
  const team = teamName.trim();
  const roles: PlannedMember["role"][] = ["manager", ...Array.from({ length: total - 2 }, () => "coder" as const), "reviewer"];
  let workers = 0;
  return roles.map((role, i) => {
    if (role === "coder") workers += 1;
    const label = role === "coder" ? `${labels.coder} ${workers}` : labels[role];
    const template: TemplateId = role === "coder" ? "coder" : role;
    return { role, template, name: `${team} · ${label}`.slice(0, 120), profileName: `${i + 1}. ${team} · ${label}`.slice(0, 40) };
  });
}
