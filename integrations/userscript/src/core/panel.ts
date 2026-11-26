// A small, isolated (shadow DOM) panel used only for pairing and for telling the owner what NEXUS waits for.
// It carries data-nexus-ignore so page-state detection never reads its own text.

let host: HTMLElement | null = null;
let shadow: ShadowRoot | null = null;

const STYLE = `
:host { all: initial; }
.panel { position: fixed; inset-block-end: 16px; inset-inline-end: 16px; z-index: 2147483646; font: 13px system-ui, sans-serif;
  background: #11151c; color: #f2f4f8; border-radius: 10px; padding: 12px 14px; box-shadow: 0 8px 30px rgba(0,0,0,.35); max-width: 300px; }
.panel h2 { font-size: 13px; margin: 0 0 6px; }
.panel p { margin: 0 0 8px; line-height: 1.4; }
.panel input { width: 120px; font: 600 14px ui-monospace, monospace; letter-spacing: 2px; padding: 4px 6px; text-transform: uppercase; }
.panel button { font: inherit; padding: 4px 10px; margin-inline-start: 6px; cursor: pointer; }
.panel .err { color: #ff9b9b; }
.panel a { color: #8fc1ff; }
.hl { position: fixed; outline: 2px solid #22c55e; background: rgba(34,197,94,.12); pointer-events: none; z-index: 2147483645; }
.hl span { position: absolute; inset-block-start: -18px; inset-inline-start: 0; background: #22c55e; color: #04130a; font: 600 11px system-ui; padding: 1px 4px; }
`;

export function overlayRoot(): ShadowRoot {
  if (shadow && host?.isConnected) return shadow;
  host = document.createElement("div");
  host.id = "nexus-connector-root";
  host.setAttribute("data-nexus-ignore", "");
  shadow = host.attachShadow({ mode: "open" });
  const style = document.createElement("style");
  style.textContent = STYLE;
  shadow.appendChild(style);
  document.documentElement.appendChild(host);
  return shadow;
}

function panelEl(): HTMLElement {
  const root = overlayRoot();
  let panel = root.querySelector<HTMLElement>(".panel");
  if (!panel) {
    panel = document.createElement("div");
    panel.className = "panel";
    panel.setAttribute("role", "dialog");
    panel.setAttribute("aria-label", "NEXUS connector");
    root.appendChild(panel);
  }
  return panel;
}

export function hidePanel(): void {
  overlayRoot().querySelector(".panel")?.remove();
}

export function showMessage(title: string, text: string, link?: { href: string; label: string }): void {
  const panel = panelEl();
  panel.replaceChildren();
  const h = document.createElement("h2");
  h.textContent = title;
  const p = document.createElement("p");
  p.textContent = text;
  panel.append(h, p);
  if (link) {
    const a = document.createElement("a");
    a.href = link.href;
    a.textContent = link.label;
    a.target = "_blank";
    a.rel = "noopener";
    panel.append(a);
  }
}

export function showPairing(onSubmit: (code: string) => void, error?: string): void {
  const panel = panelEl();
  panel.replaceChildren();
  const h = document.createElement("h2");
  h.textContent = "Connect this tab to NEXUS";
  const p = document.createElement("p");
  p.textContent = "Enter the pairing code shown in the NEXUS app.";
  const form = document.createElement("form");
  const input = document.createElement("input");
  input.name = "nexus-pairing-code";
  input.autocomplete = "off";
  input.maxLength = 8;
  input.setAttribute("aria-label", "Pairing code");
  const btn = document.createElement("button");
  btn.type = "submit";
  btn.textContent = "Pair";
  form.append(input, btn);
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const code = input.value.trim().toUpperCase();
    if (code.length >= 6) onSubmit(code);
  });
  panel.append(h, p, form);
  if (error) {
    const e = document.createElement("p");
    e.className = "err";
    e.textContent = error;
    panel.append(e);
  }
}

let flashTimer: ReturnType<typeof setInterval> | null = null;

/** "Focus this tab" fallback: the tab title blinks until the owner looks at the tab. */
export function flashTitle(): void {
  if (flashTimer) return;
  const original = document.title;
  let on = false;
  flashTimer = setInterval(() => {
    on = !on;
    document.title = on ? "● NEXUS needs you" : original;
  }, 800);
  const stop = (): void => {
    if (flashTimer) clearInterval(flashTimer);
    flashTimer = null;
    document.title = original;
    window.removeEventListener("focus", stop);
    document.removeEventListener("visibilitychange", onVisible);
  };
  const onVisible = (): void => {
    if (document.visibilityState === "visible") stop();
  };
  window.addEventListener("focus", stop);
  document.addEventListener("visibilitychange", onVisible);
  setTimeout(stop, 60_000);
}
