import type { Connection } from "../backend/api/schemas";

/** The three ways an agent (above all the manager) can think: an Arena browser profile, a local model, or Claude. */
export const CHOICES = ["arena", "local", "claude"] as const;
export type Choice = (typeof CHOICES)[number];

export const CLAUDE_MODELS = ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"] as const;

/** Which of the three a stored connection belongs to, or null for the other kinds (demo, other APIs). */
export function choiceOf(c: Pick<Connection, "kind" | "config">): Choice | null {
  if (c.kind === "browser_session") return "arena";
  if (c.kind === "local") return "local";
  if (c.kind === "api" && c.config.provider === "anthropic") return "claude";
  return null;
}
