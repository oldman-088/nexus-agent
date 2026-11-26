import { useMemo } from "react";
import { renderMarkdown } from "@/lib/sanitize";

/** Sanitized Markdown. Code blocks stay LTR inside RTL text (see `.nx-md` in styles). */
export function Markdown({ text }: { text: string }) {
  const html = useMemo(() => renderMarkdown(text), [text]);
  return <div className="nx-md text-sm leading-7" dangerouslySetInnerHTML={{ __html: html }} />;
}
