// Getting the page back to a state where a message can be typed (ported from AATM's feedback / new-session handling).
// It only clicks visible buttons and presses Escape; it never answers the page's "was this task successful?" question.
import type { Adapter } from "../types";
import { click, findComposer, firstVisible, isVisible, pressEscape, queryAll, sleep } from "./dom";

const FEEDBACK = /was this task successful/i;

async function waitFor(fn: () => boolean, timeoutMs: number, stepMs = 100): Promise<boolean> {
  const end = Date.now() + timeoutMs;
  for (;;) {
    if (fn()) return true;
    if (Date.now() > end) return false;
    await sleep(stepMs);
  }
}

function label(el: Element): string {
  return `${el.getAttribute("aria-label") ?? ""} ${el.getAttribute("title") ?? ""}`.toLowerCase();
}

/** The small panel that asks whether the task succeeded (found from its text, outside any adapter naming). */
export function findFeedbackPanel(): HTMLElement | null {
  const nodes = Array.from(document.querySelectorAll<HTMLElement>("div,section,aside,form,[role='dialog']"));
  let best: HTMLElement | null = null;
  for (const node of nodes) {
    const text = node.textContent ?? "";
    if (text.length > 800 || !FEEDBACK.test(text) || !isVisible(node)) continue;
    if (!best || text.length < (best.textContent ?? "").length) best = node;
  }
  return best;
}

function closeButtonIn(panel: HTMLElement): HTMLElement | null {
  const buttons = Array.from(panel.querySelectorAll<HTMLElement>("button,[role='button']")).filter(isVisible);
  const plain = buttons.filter((b) => {
    const t = (b.textContent ?? "").trim();
    return !/^(yes|no)$/i.test(t) && !/keep\s*working/i.test(t);
  });
  const named = plain.find((b) => /close|dismiss/.test(label(b)) || /^[×✕✖xX]$/.test((b.textContent ?? "").trim()));
  if (named) return named;
  return plain.find((b) => !(b.textContent ?? "").trim() && b.querySelector("svg")) ?? null;
}

/** Closes the feedback panel (never Yes/No). Returns true when a composer is available afterwards. */
export async function closeFeedback(adapter: Adapter, waitMs: number): Promise<boolean> {
  const ready = (): boolean => findComposer(adapter.selectors.input) !== null && !findFeedbackPanel();
  const named = firstVisible(adapter.selectors.feedback_close);
  const panel = findFeedbackPanel();
  const btn = named ?? (panel ? closeButtonIn(panel) : null);
  if (btn) {
    click(btn);
    if (await waitFor(ready, waitMs)) return true;
  }
  if (panel || named) {
    pressEscape();
    if (await waitFor(ready, waitMs)) return true;
  }
  return findComposer(adapter.selectors.input) !== null;
}

/** Starts a fresh session through the adapter's visible "new" button. Returns true when a composer appears. */
export async function startNewSession(adapter: Adapter, waitMs: number): Promise<boolean> {
  const btn = firstVisible(adapter.selectors.new_session);
  if (!btn) return false;
  click(btn);
  return waitFor(() => findComposer(adapter.selectors.input) !== null, waitMs);
}

/** Tries the safe recoveries in order until a composer is on the page. */
export async function recoverComposer(adapter: Adapter, waitMs: number): Promise<HTMLElement | null> {
  if (queryAll(adapter.selectors.feedback_close).length || findFeedbackPanel()) await closeFeedback(adapter, waitMs);
  let input = findComposer(adapter.selectors.input);
  if (input) return input;
  await startNewSession(adapter, waitMs);
  input = findComposer(adapter.selectors.input);
  return input;
}
