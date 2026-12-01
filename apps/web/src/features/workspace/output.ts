import { create } from "zustand";
import type { TerminalEntry } from "./api";

const LIVE_LIMIT = 100_000;

/** Output of commands that are still running (never stored in the query cache). */
export const useLiveOutput = create<{ text: Record<string, string>; append(runId: string, chunk: string): void; clear(runId: string): void }>((set) => ({
  text: {},
  append: (runId, chunk) => set((s) => ({ text: { ...s.text, [runId]: ((s.text[runId] ?? "") + chunk).slice(-LIVE_LIMIT) } })),
  clear: (runId) => set((s) => ({ text: { ...s.text, [runId]: "" } })),
}));

const ESC = String.fromCharCode(27);
const BEL = String.fromCharCode(7);
// Sandbox output is untrusted. Only colour sequences (CSI … m) reach the terminal; every other escape sequence
// (window titles, links, clipboard, cursor tricks) and control character is removed.
const SEQUENCES = new RegExp(`${ESC}(\\][^${BEL}${ESC}]*(${BEL}|${ESC}\\\\)?|[P^_X][^${ESC}]*(${ESC}\\\\)?|\\[[0-?]*[ -/]*[@-~]|.)?`, "g");
const SGR = new RegExp(`^${ESC}\\[[0-9;]*m$`);

export function safeTerminalText(raw: string): string {
  const colours = raw.replace(SEQUENCES, (match) => (SGR.test(match) ? match : ""));
  return [...colours].filter((c) => c === ESC || c === "\n" || c === "\t" || c.charCodeAt(0) >= 32).filter((c) => c.charCodeAt(0) < 127 || c.charCodeAt(0) > 159).join("").replace(/\n/g, "\r\n");
}

export function transcript(entries: TerminalEntry[], live: string): string {
  const blocks = entries.map((e) => {
    const head = `$ [${e.kind}] ${e.command.split("\n")[0] ?? ""}${e.command.includes("\n") ? " …" : ""}`;
    const tail = e.exit_code === 0 ? "" : `[exit ${e.exit_code}${e.timed_out ? ", timed out" : ""}]\n`;
    return `${head}\n${e.output}${e.output && !e.output.endsWith("\n") ? "\n" : ""}${tail}`;
  });
  return safeTerminalText(blocks.join("") + live);
}
