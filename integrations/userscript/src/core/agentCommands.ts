import type { Adapter, CommandName } from "../types";
import { click, firstVisible, isValidSelector, isVisible, lastVisible, queryAll, sleep, textOf } from "./dom";
import { NexusError } from "./errors";
import { highlightSelectors } from "./highlight";
import { normalizeText } from "./normalizer";
import { detectCondition, isGenerating } from "./pageState";
import { type ActiveRequest, type PageContext, submitText } from "./requestManager";

export const READ_ONLY = new Set<CommandName>(["read_last_reply", "selector_test"]);

export interface CommandHooks {
  onSubmitted(): void;
  stopActive(): void;
}

function mustClick(selector: string | undefined, what: string): void {
  if (!selector) throw new NexusError("SELECTOR_NOT_FOUND", `This adapter has no ${what} selector.`);
  const el = firstVisible(selector);
  if (!el) throw new NexusError("COMMAND_FAILED", `The ${what} button is not visible.`);
  click(el);
}

function selectRepo(adapter: Adapter, repo: string): Record<string, unknown> {
  const el = firstVisible(adapter.selectors.repo_selector);
  if (!el) throw new NexusError("SELECTOR_NOT_FOUND", "The repository selector was not found.");
  if (!(el instanceof HTMLSelectElement)) throw new NexusError("COMMAND_FAILED", "The repository selector is not a list.");
  const option = Array.from(el.options).find((o) => o.value === repo || o.text.trim() === repo);
  if (!option) throw new NexusError("COMMAND_FAILED", "That repository is not offered by the page.");
  const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")?.set;
  if (setter) setter.call(el, option.value);
  else el.value = option.value;
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
  if (el.value !== option.value) throw new NexusError("COMMAND_FAILED", "The repository could not be selected.");
  return { repo: option.value };
}

export function selectorReport(adapter: Adapter, highlight: boolean): Record<string, unknown> {
  const results: Record<string, { selector: string; count: number; visible: number; valid: boolean }> = {};
  for (const [name, selector] of Object.entries(adapter.selectors)) {
    if (!selector) continue;
    const valid = isValidSelector(selector);
    const all = queryAll(selector);
    results[name] = { selector, count: all.length, visible: all.filter(isVisible).length, valid };
  }
  const passed = (results.input?.visible ?? 0) > 0 && (results.send?.visible ?? 0) > 0;
  if (highlight) highlightSelectors(adapter);
  return { passed, selectors: results, condition: detectCondition(adapter).condition };
}

export async function runCommand(
  ctx: PageContext,
  active: ActiveRequest,
  name: CommandName,
  args: { text?: string; repo?: string; highlight?: boolean },
  hooks: CommandHooks,
): Promise<Record<string, unknown>> {
  const adapter = ctx.adapter();
  const s = adapter.selectors;
  if (!READ_ONLY.has(name) && name !== "stop" && detectCondition(adapter).condition !== "ok") {
    ctx.reportCondition();
    throw new NexusError("USER_ACTION_REQUIRED", "The page needs the owner first.");
  }
  switch (name) {
    case "read_last_reply": {
      // The question is returned with the reply, so the caller can tell whether this answers what it asked: a reply
      // that stands before the newest question answers an older one and is not reported.
      const asked = lastVisible(s.user_message);
      const last = lastVisible(s.reply_container);
      const el = last && (!asked || asked.compareDocumentPosition(last) & Node.DOCUMENT_POSITION_FOLLOWING) ? last : null;
      return {
        found: !!el,
        text: el ? normalizeText(textOf(el, s.reply_exclude)) : "",
        question: asked ? normalizeText(textOf(asked)) : "",
        generating: isGenerating(adapter),
      };
    }
    case "selector_test":
      return selectorReport(adapter, args.highlight !== false);
    case "stop": {
      hooks.stopActive();
      const el = firstVisible(s.stop);
      if (el) click(el);
      return { stopped: !!el };
    }
    case "new_session":
      mustClick(s.new_session, "new session");
      return { clicked: true };
    case "select_repo":
      return selectRepo(adapter, args.repo ?? "");
    case "submit": {
      if (args.repo) selectRepo(adapter, args.repo);
      await submitText(ctx, active, args.text ?? "");
      hooks.onSubmitted();
      return { submitted: true };
    }
    case "keep_working":
      mustClick(s.keep_working, "keep working");
      hooks.onSubmitted();
      return { clicked: true };
    case "create_pr": {
      mustClick(s.create_pr, "create PR");
      for (let i = 0; i < 30; i++) {
        const link = firstVisible(s.pr_link);
        if (link) {
          const href = link instanceof HTMLAnchorElement ? link.href : null;
          return { clicked: true, pr_url: href, pr_text: normalizeText(textOf(link)).slice(0, 200) };
        }
        await sleep(100);
      }
      return { clicked: true, pr_url: null };
    }
    case "close_feedback": {
      const el = firstVisible(s.feedback_close);
      if (el) click(el);
      return { closed: !!el };
    }
    default:
      throw new NexusError("COMMAND_FAILED", "Unknown command.");
  }
}
