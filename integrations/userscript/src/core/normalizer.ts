import { MAX_RESPONSE_CHARS } from "./limits";

/** Normalizes rendered reply text: unified newlines, no trailing spaces, no leading/trailing blank lines. */
export function normalizeText(raw: string): string {
  const text = raw
    .replace(/\r\n?/g, "\n")
    .replace(/\u00a0/g, " ")
    .split("\n")
    .map((line) => line.replace(/[ \t]+$/g, ""))
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  return text.slice(0, MAX_RESPONSE_CHARS);
}
