// Visible-UI helpers. The userscript only types into inputs, clicks buttons and reads rendered text.

/**
 * A selector is plain CSS, optionally followed by a text filter: ``button >> text=/^keep\s*working$/i``.
 * The filter keeps only the elements whose visible text (spaces collapsed) matches the regular expression.
 * This lets an adapter name a button by its label when the page has no stable class or id.
 */
const TEXT_FILTER = /^(.*?)\s*>>\s*text=\/(.+)\/([a-z]*)\s*$/s;

export interface ParsedSelector {
  css: string;
  text: RegExp | null;
}

export function parseSelector(selector: string): ParsedSelector | null {
  const m = TEXT_FILTER.exec(selector);
  if (!m) return { css: selector, text: null };
  const css = (m[1] ?? "").trim();
  if (!css) return null;
  try {
    return { css, text: new RegExp(m[2] ?? "", m[3] ?? "") };
  } catch {
    return null;
  }
}

/** True when the selector parses and its CSS part is valid on this page. */
export function isValidSelector(selector: string, root: ParentNode = document): boolean {
  const parsed = parseSelector(selector);
  if (!parsed) return false;
  try {
    root.querySelector(parsed.css);
    return true;
  } catch {
    return false;
  }
}

function labelText(el: Element): string {
  return ((el as HTMLElement).innerText ?? el.textContent ?? "").replace(/\s+/g, " ").trim();
}

export function queryAll(selector: string | undefined, root: ParentNode = document): Element[] {
  if (!selector) return [];
  const parsed = parseSelector(selector);
  if (!parsed) return [];
  try {
    const found = Array.from(root.querySelectorAll(parsed.css));
    const { text } = parsed;
    return text ? found.filter((el) => text.test(labelText(el))) : found;
  } catch {
    return []; // an invalid selector in an edited adapter is reported by the selector test
  }
}

export function isVisible(el: Element | null | undefined): el is HTMLElement {
  if (!el || !(el instanceof HTMLElement) || !el.isConnected) return false;
  if (el.closest("[hidden]")) return false;
  const check = (el as HTMLElement & { checkVisibility?: () => boolean }).checkVisibility;
  if (typeof check === "function") return check.call(el);
  let node: HTMLElement | null = el;
  while (node) {
    const style = getComputedStyle(node);
    if (style.display === "none" || style.visibility === "hidden") return false;
    node = node.parentElement;
  }
  return true;
}

/**
 * Stricter than ``isVisible``: also false for ``visibility: hidden`` and ``opacity: 0``. Used for human-check rules,
 * because a solved or idle challenge widget (reCAPTCHA) stays in the page, parked off-screen and hidden this way.
 */
export function isShown(el: Element | null | undefined): el is HTMLElement {
  if (!isVisible(el)) return false;
  const check = (el as HTMLElement & { checkVisibility?: (o?: object) => boolean }).checkVisibility;
  if (typeof check === "function") return check.call(el, { visibilityProperty: true, opacityProperty: true });
  let node: HTMLElement | null = el;
  while (node) {
    const style = getComputedStyle(node);
    if (style.visibility === "hidden" || style.opacity === "0") return false;
    node = node.parentElement;
  }
  return true;
}

export function firstVisible(selector: string | undefined): HTMLElement | null {
  for (const el of queryAll(selector)) if (isVisible(el)) return el;
  return null;
}

export function lastVisible(selector: string | undefined): HTMLElement | null {
  const all = queryAll(selector).filter(isVisible);
  return all.length ? all[all.length - 1]! : null;
}

export function countVisible(selector: string | undefined): number {
  return queryAll(selector).filter(isVisible).length;
}

/** Types text the way a React/Vue app expects: native value setter, then input/change events. */
export function typeInto(el: HTMLElement, text: string): void {
  el.focus();
  if (el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement) {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
    if (setter) setter.call(el, text);
    else el.value = text;
  } else {
    el.textContent = text;
  }
  el.dispatchEvent(new Event("input", { bubbles: true }));
  el.dispatchEvent(new Event("change", { bubbles: true }));
}

/** The composer: of all visible input candidates the lowest box on the page (ported from AATM's findInput). */
export function findComposer(selector: string | undefined): HTMLElement | null {
  const candidates = queryAll(selector).filter(isVisible);
  if (candidates.length <= 1) return candidates[0] ?? null;
  const sized = candidates.filter((el) => {
    const r = el.getBoundingClientRect();
    return r.width > 50 && r.height > 10;
  });
  const pool = sized.length ? sized : candidates;
  let best = pool[0]!;
  let bestTop = best.getBoundingClientRect().top + window.scrollY;
  for (const el of pool) {
    const top = el.getBoundingClientRect().top + window.scrollY;
    if (top > bestTop) {
      best = el;
      bestTop = top;
    }
  }
  return best;
}

/**
 * Puts ``text`` into the box the way a person's paste would: ``execCommand('insertText')`` first (React and rich editors
 * track it), then the native setter / events as a fallback (ported from AATM's setInputText).
 */
export function setText(el: HTMLElement, text: string): void {
  el.focus();
  const isField = el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement;
  if (isField) {
    el.select();
  } else if (el.isContentEditable) {
    const range = document.createRange();
    range.selectNodeContents(el);
    const sel = window.getSelection();
    sel?.removeAllRanges();
    sel?.addRange(range);
  }
  let ok: boolean;
  try {
    ok = typeof document.execCommand === "function" && document.execCommand(text ? "insertText" : "delete", false, text || undefined);
  } catch {
    ok = false;
  }
  if (!ok || inputValue(el) !== text) typeInto(el, text);
}

export function pressEnter(el: HTMLElement): void {
  for (const type of ["keydown", "keypress", "keyup"]) {
    el.dispatchEvent(new KeyboardEvent(type, { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true }));
  }
}

export function pressEscape(): void {
  for (const target of [document.activeElement ?? document.body, document.body, document]) {
    for (const type of ["keydown", "keyup"]) {
      target.dispatchEvent(new KeyboardEvent(type, { key: "Escape", code: "Escape", keyCode: 27, which: 27, bubbles: true, cancelable: true }));
    }
  }
}

export function inputValue(el: HTMLElement): string {
  if (el instanceof HTMLTextAreaElement || el instanceof HTMLInputElement) return el.value;
  return el.textContent ?? "";
}

export function click(el: HTMLElement): void {
  el.click();
}

/** Rendered text of an element, without parts matched by ``exclude`` (copy buttons, hidden markers...). */
export function textOf(el: Element, exclude?: string): string {
  if (!exclude) return (el as HTMLElement).innerText ?? el.textContent ?? "";
  const parts: string[] = [];
  const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  let node = walker.nextNode();
  while (node) {
    const parent = node.parentElement;
    let skip: boolean;
    try {
      skip = !!parent && parent !== el && !!parent.closest(exclude) && el.contains(parent.closest(exclude));
    } catch {
      skip = false;
    }
    if (!skip) parts.push(node.textContent ?? "");
    node = walker.nextNode();
  }
  return parts.join("");
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}
