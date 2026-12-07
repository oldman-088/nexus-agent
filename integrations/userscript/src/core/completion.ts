import type { Adapter } from "../types";
import { NexusError } from "./errors";

export interface CompletionProbe {
  /** Current reply text ("" when no new reply exists yet). */
  text(): string;
  generating(): boolean;
  /** "blocked" pauses the clock (a human is handling the page); an error code aborts. */
  check(): "ok" | "blocked" | NexusError;
  cancelled(): boolean;
}

export interface CompletionOptions {
  tickMs?: number;
  now?: () => number;
  timeoutMs?: number;
  /** Give up as uncertain when no reply text has appeared and nothing is generating after this long (a page that lost the conversation). */
  noReplyMs?: number;
}

/**
 * Completion rule: the generating indicator is gone AND the reply text has been stable for ``stable_ms``,
 * with a hard timeout. Time spent waiting for a human does not count toward the timeout.
 */
export async function waitForCompletion(adapter: Adapter, probe: CompletionProbe, opts: CompletionOptions = {}): Promise<string> {
  const tick = opts.tickMs ?? 100;
  const now = opts.now ?? (() => Date.now());
  const stableMs = adapter.completion.stable_ms;
  const timeoutMs = Math.min(opts.timeoutMs ?? adapter.completion.timeout_ms, adapter.completion.timeout_ms);
  let elapsed = 0;
  let last = now();
  let lastText: string | null = null;
  let stableSince = 0;
  let sawText = false;
  for (;;) {
    await new Promise((resolve) => setTimeout(resolve, tick));
    const t = now();
    const step = t - last;
    last = t;
    if (probe.cancelled()) throw new NexusError("CANCELLED", "Cancelled.");
    const state = probe.check();
    if (state instanceof NexusError) throw state;
    if (state === "blocked") {
      stableSince = t; // a human is on the page: restart the stability window afterwards
      continue;
    }
    elapsed += step;
    if (elapsed > timeoutMs) throw new NexusError("GENERATION_TIMEOUT", "No complete answer before the timeout.");
    const text = probe.text();
    if (text) sawText = true;
    if (!sawText && opts.noReplyMs !== undefined && elapsed > opts.noReplyMs && !probe.generating()) {
      throw new NexusError("UNCERTAIN_SUBMISSION", "After the reload the page shows no answer to this request.");
    }
    if (probe.generating() || !text) {
      lastText = null;
      continue;
    }
    if (text !== lastText) {
      lastText = text;
      stableSince = t;
      continue;
    }
    if (t - stableSince >= stableMs) return text;
  }
}
