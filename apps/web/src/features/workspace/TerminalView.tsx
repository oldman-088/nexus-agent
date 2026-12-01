import "@xterm/xterm/css/xterm.css";
import { FitAddon } from "@xterm/addon-fit";
import { Terminal } from "@xterm/xterm";
import { useEffect, useRef } from "react";
import { usePreferences } from "@/stores/preferences";

function themeFromTokens(): { background: string; foreground: string; cursor: string } {
  const css = getComputedStyle(document.documentElement);
  const background = css.getPropertyValue("--nx-surface-2").trim();
  return { background, foreground: css.getPropertyValue("--nx-text").trim(), cursor: background };
}

/** Read-only terminal. `text` is already sanitized (see output.ts). */
export default function TerminalView({ text, label }: { text: string; label: string }) {
  const host = useRef<HTMLDivElement>(null);
  const term = useRef<Terminal | null>(null);
  const written = useRef("");
  const theme = usePreferences((s) => s.theme);

  useEffect(() => {
    if (!host.current) return;
    const t = new Terminal({ disableStdin: true, screenReaderMode: true, fontFamily: "JetBrains Mono, monospace", fontSize: 13, scrollback: 5000, cursorBlink: false });
    const fit = new FitAddon();
    t.loadAddon(fit);
    t.open(host.current);
    fit.fit();
    const observer = new ResizeObserver(() => fit.fit());
    observer.observe(host.current);
    term.current = t;
    written.current = "";
    return () => {
      observer.disconnect();
      t.dispose();
      term.current = null;
    };
  }, []);

  useEffect(() => {
    if (term.current) term.current.options.theme = themeFromTokens();
  }, [theme]);

  useEffect(() => {
    const t = term.current;
    if (!t) return;
    if (text.startsWith(written.current)) t.write(text.slice(written.current.length));
    else {
      t.reset();
      t.write(text);
    }
    written.current = text;
  }, [text]);

  return <div ref={host} dir="ltr" role="group" aria-label={label} className="h-[28rem] overflow-hidden rounded-nx-md border border-nx-border bg-nx-surface-2 p-2" data-testid="terminal" />;
}
