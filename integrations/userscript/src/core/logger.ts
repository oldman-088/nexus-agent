// Logs ids, states and lengths only: never prompt or reply text, never credentials.
type Level = "debug" | "info" | "warn" | "error";

const PREFIX = "[NEXUS]";

export const logger = {
  enabled: true,
  log(level: Level, event: string, fields: Record<string, string | number | boolean | null | undefined> = {}): void {
    if (!this.enabled) return;
    const fn = level === "error" ? console.error : level === "warn" ? console.warn : console.info;
    fn(PREFIX, event, fields);
  },
  info(event: string, fields?: Record<string, string | number | boolean | null | undefined>): void {
    this.log("info", event, fields);
  },
  warn(event: string, fields?: Record<string, string | number | boolean | null | undefined>): void {
    this.log("warn", event, fields);
  },
};
