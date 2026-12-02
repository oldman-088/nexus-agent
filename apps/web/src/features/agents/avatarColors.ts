// Avatar colours are user data (a hex string stored on the agent and used by the Command Bridge),
// not UI styling, so this file is exempt from the no-hardcoded-color rule.
export const DEFAULT_AVATAR = "#6aa6ff";

/** Colours for the ready-made agent templates (see templates.ts). */
export const TEMPLATE_COLORS = {
  manager: "#f5a524",
  coder: "#6aa6ff",
  reviewer: "#a78bfa",
  researcher: "#34d399",
  writer: "#f472b6",
  analyst: "#22d3ee",
  operator: "#fb923c",
  blank: DEFAULT_AVATAR,
} as const;
