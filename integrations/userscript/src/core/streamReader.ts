import type { Adapter } from "../types";
import { isVisible, queryAll, textOf } from "./dom";
import { normalizeText } from "./normalizer";

/** A short stable key of a reply's text (length + hash), so a baseline of many long replies stays small in storage. */
export function replyKey(text: string): string {
  let h = 5381;
  for (let i = 0; i < text.length; i++) h = ((h * 33) ^ text.charCodeAt(i)) | 0;
  return `${text.length}:${(h >>> 0).toString(36)}`;
}

export type DeltaSink = (offset: number, text: string) => void;

/**
 * Watches the reply container with a MutationObserver and emits text deltas while the reply is generated.
 * A delta is (offset, text): the receiver keeps content[:offset] + text, so rewrites of earlier text are handled.
 */
export class StreamReader {
  private sent = "";
  private observer: MutationObserver | null = null;
  private scheduled = false;

  constructor(
    private readonly adapter: Adapter,
    private readonly baselineCount: number,
    private readonly sink: DeltaSink,
    /** Keys (``replyKey``) of the replies on the page when the request was sent, visible or not; see ``currentReply``. */
    private readonly baselineTexts?: readonly string[],
  ) {}

  /** The key of every reply container now, in page order, visible or not. */
  static snapshot(adapter: Adapter): string[] {
    return queryAll(adapter.selectors.reply_container).map((el) => replyKey(normalizeText(textOf(el, adapter.selectors.reply_exclude))));
  }

  /**
   * The newest reply that is not one of the replies present when the request was sent. Matching by text (not by
   * position or visibility) keeps this right when the page hides, re-renders or reorders old messages, or hides the
   * whole transcript behind a panel while it works.
   */
  currentReply(): Element | null {
    if (this.baselineTexts) {
      const remaining = new Map<string, number>();
      for (const t of this.baselineTexts) remaining.set(t, (remaining.get(t) ?? 0) + 1);
      let found: Element | null = null;
      for (const el of queryAll(this.adapter.selectors.reply_container)) {
        const text = normalizeText(textOf(el, this.adapter.selectors.reply_exclude));
        const key = replyKey(text);
        const left = remaining.get(key) ?? 0;
        if (left > 0) remaining.set(key, left - 1);
        else if (text) found = el;
      }
      return found;
    }
    // Only visible replies: the baseline counts visible ones, and a page can keep hidden old messages in the DOM.
    const replies = queryAll(this.adapter.selectors.reply_container).filter(isVisible);
    if (replies.length <= this.baselineCount) return null;
    return replies[replies.length - 1] ?? null;
  }

  currentText(): string {
    const el = this.currentReply();
    return el ? normalizeText(textOf(el, this.adapter.selectors.reply_exclude)) : "";
  }

  start(root: Node = document.body): void {
    this.observer = new MutationObserver(() => this.schedule());
    this.observer.observe(root, { childList: true, subtree: true, characterData: true });
  }

  private schedule(): void {
    if (this.scheduled) return;
    this.scheduled = true;
    setTimeout(() => {
      this.scheduled = false;
      this.flush();
    }, 50);
  }

  /** Sends whatever changed since the last delta. Returns the full current text. */
  flush(): string {
    const text = this.currentText();
    if (text === this.sent) return text;
    let common = 0;
    const max = Math.min(text.length, this.sent.length);
    while (common < max && text.charCodeAt(common) === this.sent.charCodeAt(common)) common++;
    this.sink(common, text.slice(common));
    this.sent = text;
    return text;
  }

  stop(): void {
    this.observer?.disconnect();
    this.observer = null;
  }
}
