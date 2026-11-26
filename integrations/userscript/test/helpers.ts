import { readFileSync } from "node:fs";
import { join } from "node:path";
import { parse } from "yaml";
import type { Adapter, OutboundMessage } from "../src/types";
import type { PageContext } from "../src/core/requestManager";

export function loadAdapter(name = "mock"): Adapter {
  const text = readFileSync(join(__dirname, "..", "adapters", `${name}.yaml`), "utf8");
  return parse(text) as Adapter;
}

/** Fast timings so tests run quickly; the logic is the same as in production. */
export function fastAdapter(): Adapter {
  const a = loadAdapter();
  a.completion = { stable_ms: 150, timeout_ms: 2000, start_timeout_ms: 400, idle_ms: 200, tool_limit_settle_ms: 0 };
  return a;
}

export function chatPage(): void {
  document.body.innerHTML = `
    <section id="messages"></section>
    <div id="banners"></div>
    <form id="form"><textarea id="composer"></textarea><button id="stop" type="button" hidden>Stop</button><button id="send" type="submit">Send</button></form>`;
}

export interface FakeProvider {
  respond(text: string, opts?: { chunks?: number; stepMs?: number; stall?: boolean }): void;
}

/** Wires the fixture's form like a provider: user bubble, then a streamed assistant reply. */
export function fakeProvider(onSend: (text: string, p: FakeProvider) => void): void {
  const form = document.getElementById("form") as HTMLFormElement;
  const composer = document.getElementById("composer") as HTMLTextAreaElement;
  const messages = document.getElementById("messages")!;
  const provider: FakeProvider = {
    respond(text, opts = {}) {
      const div = document.createElement("div");
      div.setAttribute("data-role", "assistant");
      div.setAttribute("data-generating", "true");
      messages.appendChild(div);
      const chunks = opts.chunks ?? 4;
      let i = 0;
      const timer = setInterval(() => {
        i++;
        div.textContent = text.slice(0, Math.ceil((text.length * i) / chunks));
        if (opts.stall && i >= 2) return;
        if (i >= chunks) {
          clearInterval(timer);
          div.setAttribute("data-generating", "false");
        }
      }, opts.stepMs ?? 30);
    },
  };
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const text = composer.value;
    const user = document.createElement("div");
    user.setAttribute("data-role", "user");
    user.textContent = text;
    messages.appendChild(user);
    composer.value = "";
    onSend(text, provider);
  });
}

export function context(adapter: Adapter): { ctx: PageContext; sent: OutboundMessage[] } {
  const sent: OutboundMessage[] = [];
  return { sent, ctx: { adapter: () => adapter, send: (m) => sent.push(m), reportCondition: () => undefined } };
}

export function results(sent: OutboundMessage[]): Extract<OutboundMessage, { type: "result" }>[] {
  return sent.filter((m): m is Extract<OutboundMessage, { type: "result" }> => m.type === "result");
}
