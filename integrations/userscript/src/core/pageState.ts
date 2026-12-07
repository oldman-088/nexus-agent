import type { Adapter, AgentState, Condition, Rule } from "../types";
import { firstVisible, isShown, isVisible, queryAll } from "./dom";

export interface ConditionReport {
  condition: Condition;
  reason: string | null;
}

/** Visible page text outside the conversation (so a prompt that quotes a phrase never triggers a rule). */
export function chromeText(adapter: Adapter, doc: Document = document): string {
  const body = doc.body;
  if (!body) return "";
  const skip = [adapter.selectors.reply_container, adapter.selectors.user_message, "[data-nexus-ignore]", "#nexus-connector-root"]
    .filter(Boolean)
    .join(", ");
  const parts: string[] = [];
  const walker = doc.createTreeWalker(body, NodeFilter.SHOW_TEXT);
  let node = walker.nextNode();
  while (node) {
    const parent = node.parentElement;
    let excluded: boolean;
    try {
      excluded = !parent || !!parent.closest(skip) || !isVisible(parent) || parent.closest("script, style, noscript") !== null;
    } catch {
      excluded = true;
    }
    if (!excluded) parts.push(node.textContent ?? "");
    node = walker.nextNode();
  }
  return parts.join(" ").toLowerCase().replace(/\s+/g, " ");
}

function ruleHit(rule: Rule | undefined, text: string): string | null {
  if (!rule) return null;
  for (const selector of rule.selectors ?? []) {
    const hit = queryAll(selector).find(isShown);
    if (hit) return `element ${selector}`;
  }
  for (const phrase of rule.phrases ?? []) {
    if (text.includes(phrase.toLowerCase())) return `text "${phrase}"`;
  }
  return null;
}

/**
 * Detects anything that a human must handle. Order matters: a human check wins over everything else.
 * Nothing here ever tries to solve or bypass a check.
 */
export function detectCondition(adapter: Adapter, doc: Document = document): ConditionReport {
  const text = chromeText(adapter, doc);
  const human = ruleHit(adapter.stop_rules, text);
  if (human) return { condition: "waiting_for_user", reason: `human check: ${human}` };
  const expired = ruleHit(adapter.error_rules?.session_expired, text);
  if (expired) return { condition: "session_expired", reason: `session expired: ${expired}` };
  const limited = ruleHit(adapter.error_rules?.rate_limited, text);
  if (limited) return { condition: "rate_limited", reason: `rate limited: ${limited}` };
  const error = ruleHit(adapter.error_rules?.provider_error, text);
  if (error) return { condition: "provider_error", reason: `provider error: ${error}` };
  return { condition: "ok", reason: null };
}

export function isGenerating(adapter: Adapter): boolean {
  return !!firstVisible(adapter.selectors.generating) || !!firstVisible(adapter.selectors.stop);
}

export function isAgentPage(adapter: Adapter): boolean {
  return !!adapter.selectors.agent_marker && queryAll(adapter.selectors.agent_marker).length > 0;
}

export interface AgentMonitor {
  lastBusyAt: number;
  submittedAt: number;
}

/** Agent-mode page state, in priority order (see docs/PROTOCOL.md). */
export function computeAgentState(adapter: Adapter, mon: AgentMonitor, condition: Condition, now: number): AgentState {
  if (condition === "waiting_for_user") return "needs_human";
  if (condition === "session_expired") return "offline";
  const s = adapter.selectors;
  const generating = isGenerating(adapter);
  if (generating) {
    mon.lastBusyAt = now;
    return "generating";
  }
  if (firstVisible(s.pr_ready)) return "pr_ready";
  const settle = adapter.completion.tool_limit_settle_ms ?? 0;
  if (firstVisible(s.tool_call_limit) && now - mon.submittedAt >= settle) return "tool_call_limit";
  if (firstVisible(s.keep_working)) return "keep_working_visible";
  const idleMs = adapter.completion.idle_ms ?? 5000;
  const lastActive = Math.max(mon.lastBusyAt, mon.submittedAt);
  if (lastActive > 0 && now - lastActive < idleMs) return "generating";
  if (lastActive > 0) return "idle";
  return firstVisible(s.input) ? "ready" : "offline";
}
