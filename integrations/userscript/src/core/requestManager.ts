import type { Adapter, Send } from "../types";
import { waitForCompletion } from "./completion";
import { click, countVisible, findComposer, firstVisible, inputValue, pressEnter, setText, sleep } from "./dom";
import { NexusError, toResultError } from "./errors";
import { MAX_PROMPT_CHARS } from "./limits";
import { logger } from "./logger";
import { detectCondition, isGenerating } from "./pageState";
import { recoverComposer } from "./recovery";
import { storage } from "./storage";
import { StreamReader } from "./streamReader";
import type { ResumeRecord } from "./storage";

export interface ActiveRequest {
  requestId: string;
  cancelled: boolean;
}

export interface PageContext {
  adapter(): Adapter;
  send: Send;
  /** Called when the page shows a condition that a human must handle (reported to the bridge right away). */
  reportCondition(): void;
}

function conditionError(adapter: Adapter): NexusError | "blocked" | null {
  const { condition } = detectCondition(adapter);
  if (condition === "waiting_for_user") return "blocked";
  if (condition === "session_expired") return new NexusError("SESSION_EXPIRED", "The provider session expired; sign in again.");
  if (condition === "rate_limited") return new NexusError("RATE_LIMITED", "The provider reports a rate limit.");
  if (condition === "provider_error") return new NexusError("PROVIDER_ERROR", "The provider page shows an error.");
  return null;
}

/** Waits while a human handles the page. Fails on any other condition. */
async function waitUntilClear(ctx: PageContext, active: ActiveRequest): Promise<void> {
  for (;;) {
    if (active.cancelled) throw new NexusError("CANCELLED", "Cancelled.");
    const state = conditionError(ctx.adapter());
    if (state === null) return;
    if (state !== "blocked") throw state;
    ctx.reportCondition();
    await sleep(250);
  }
}

export interface Submission {
  baselineReplies: number;
  baselineTexts: string[];
}

/**
 * Types ``text`` into the visible input and presses the visible send button, then confirms that the page
 * accepted it. Never resubmits on its own: an unconfirmed send is reported as SEND_FAILED.
 */
export async function submitText(ctx: PageContext, active: ActiveRequest, text: string): Promise<Submission> {
  const adapter = ctx.adapter();
  if (text.length > MAX_PROMPT_CHARS) throw new NexusError("SEND_FAILED", "The prompt is longer than the limit.");
  await waitUntilClear(ctx, active);
  if (firstVisible(adapter.selectors.tool_call_limit) && !adapter.selectors.agent_marker) {
    throw new NexusError("TOOL_CALL_LIMIT", "The provider reports a tool-call limit.");
  }
  const startTimeout = adapter.completion.start_timeout_ms ?? 10_000;
  // A page that is still generating gets a short grace period before we give up.
  const busyDeadline = Date.now() + startTimeout;
  while (isGenerating(adapter)) {
    if (Date.now() > busyDeadline) throw new NexusError("SEND_FAILED", "The page is still busy with an earlier answer.");
    await sleep(200);
  }
  const input = findComposer(adapter.selectors.input) ?? (await recoverComposer(adapter, Math.min(startTimeout, 3000)));
  if (!input) throw new NexusError("SELECTOR_NOT_FOUND", "The input box was not found (selector: input).");

  const baselineReplies = countVisible(adapter.selectors.reply_container);
  const baselineTexts = StreamReader.snapshot(adapter);
  const baselineUsers = countVisible(adapter.selectors.user_message);
  setText(input, text);
  await sleep(80);
  // Some pages (Arena) draw the send button only once the box holds text, so it is looked up after typing.
  let sendBtn = firstVisible(adapter.selectors.send);
  for (let i = 0; i < 30 && (!sendBtn || (sendBtn as HTMLButtonElement).disabled); i++) {
    await sleep(100);
    sendBtn = firstVisible(adapter.selectors.send);
  }
  if (sendBtn) {
    click(sendBtn);
  } else {
    // No send button drawn: submit the form, or press Enter in the box, once. Still no resubmission afterwards.
    const form = input.closest("form");
    if (form && typeof form.requestSubmit === "function") form.requestSubmit();
    else pressEnter(input);
  }

  const accepted = (): boolean =>
    countVisible(adapter.selectors.user_message) > baselineUsers ||
    countVisible(adapter.selectors.reply_container) > baselineReplies ||
    StreamReader.snapshot(adapter).length > baselineTexts.length ||
    isGenerating(adapter) ||
    inputValue(input).trim() !== text.trim();
  const deadline = Date.now() + startTimeout;
  while (Date.now() < deadline) {
    if (accepted()) return { baselineReplies, baselineTexts };
    const state = conditionError(adapter);
    if (state instanceof NexusError) throw state;
    if (state === "blocked") {
      ctx.reportCondition();
      return { baselineReplies, baselineTexts }; // the page asked for a human right after the send: the reply follows later
    }
    await sleep(100);
  }
  throw new NexusError("SEND_FAILED", "The page did not accept the message.");
}

/** Baseline of the replies on the page when a request was accepted, for telling its answer apart (see StreamReader). */
interface ReplyBaseline {
  baselineReplies: number;
  baselineTexts: string[];
}

/** Reads the reply as it streams and reports it once the page is done. Shared by a fresh prompt and one resumed after a reload. */
async function awaitReply(
  ctx: PageContext,
  active: ActiveRequest,
  base: ReplyBaseline,
  timeoutMs: number,
  started: number,
  noReplyMs?: number,
): Promise<void> {
  let reader: StreamReader | null = null;
  try {
    const adapter = ctx.adapter();
    reader = new StreamReader(
      adapter,
      base.baselineReplies,
      (offset, delta) => ctx.send({ type: "delta", request_id: active.requestId, offset, text: delta }),
      base.baselineTexts,
    );
    reader.start();
    const r = reader;
    const content = await waitForCompletion(
      adapter,
      {
        text: () => r.flush(),
        generating: () => isGenerating(ctx.adapter()),
        check: () => {
          const state = conditionError(ctx.adapter());
          if (state === "blocked") ctx.reportCondition();
          return state ?? "ok";
        },
        cancelled: () => active.cancelled,
      },
      { timeoutMs, noReplyMs },
    );
    ctx.send({ type: "result", request_id: active.requestId, ok: true, content });
    logger.info("prompt completed", { request: active.requestId, chars: content.length, ms: Date.now() - started });
  } catch (err) {
    const error = toResultError(err);
    if (error.code !== "CANCELLED") {
      ctx.send({ type: "result", request_id: active.requestId, ok: false, error });
    }
    logger.warn("prompt failed", { request: active.requestId, code: error.code, ms: Date.now() - started });
  } finally {
    reader?.stop();
    storage.setInflight(null);
    storage.setResume(null);
  }
}

/** Runs one chat prompt: submit, stream deltas, detect completion, report the normalized result. */
export async function handlePrompt(
  ctx: PageContext,
  active: ActiveRequest,
  text: string,
  timeoutMs: number,
): Promise<void> {
  const started = Date.now();
  storage.setInflight(active.requestId);
  let base: ReplyBaseline;
  try {
    base = await submitText(ctx, active, text);
  } catch (err) {
    const error = toResultError(err);
    if (error.code !== "CANCELLED") ctx.send({ type: "result", request_id: active.requestId, ok: false, error });
    logger.warn("prompt failed", { request: active.requestId, code: error.code, ms: Date.now() - started });
    storage.setInflight(null);
    return;
  }
  // The page accepted the message. If the page reloads from here on (the Arena agent does), the new page carries
  // on reading the answer instead of reporting the request as uncertain. The prompt is never sent again.
  storage.setResume({ requestId: active.requestId, baselineTexts: base.baselineTexts, deadline: started + timeoutMs, startedAt: started });
  await awaitReply(ctx, active, base, timeoutMs, started);
}

const RESUME_NO_REPLY_MS = 60_000;

/** After a reload: carry on with a request that was already accepted. Never submits anything. */
export async function resumePrompt(ctx: PageContext, active: ActiveRequest, rec: ResumeRecord): Promise<void> {
  storage.setInflight(active.requestId);
  const remaining = Math.max(1000, rec.deadline - Date.now());
  const baselineTexts = rec.baselineTexts;
  logger.info("resuming request after reload", { request: active.requestId });
  await awaitReply(ctx, active, { baselineReplies: baselineTexts.length, baselineTexts }, remaining, rec.startedAt, RESUME_NO_REPLY_MS);
}
