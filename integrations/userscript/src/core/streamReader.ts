import type { Adapter } from "../types";
import { queryAll, textOf } from "./dom";
import { normalizeText } from "./normalizer";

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
  ) {}

  /** The reply that appeared after the baseline, or null while none has. */
  currentReply(): Element | null {
    const replies = queryAll(this.adapter.selectors.reply_container);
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
