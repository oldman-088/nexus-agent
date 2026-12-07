import { afterEach, describe, expect, it } from "vitest";
import { waitForCompletion } from "../src/core/completion";
import { NexusError } from "../src/core/errors";
import { normalizeText } from "../src/core/normalizer";
import { computeAgentState, detectCondition } from "../src/core/pageState";
import { StreamReader } from "../src/core/streamReader";
import { chatPage, fastAdapter } from "./helpers";

afterEach(() => {
  document.body.innerHTML = "";
});

describe("normalizer", () => {
  it("normalizes whitespace and newlines", () => {
    expect(normalizeText("  Hello\r\nworld  \n\n\n\nbye  ")).toBe("Hello\nworld\n\nbye");
  });
});

describe("streaming reader", () => {
  it("emits offset deltas for a growing reply, including rewrites", () => {
    chatPage();
    const adapter = fastAdapter();
    const deltas: [number, string][] = [];
    const reader = new StreamReader(adapter, 0, (o, t) => deltas.push([o, t]));
    const reply = document.createElement("div");
    reply.setAttribute("data-role", "assistant");
    document.getElementById("messages")!.appendChild(reply);
    reply.textContent = "Hel";
    reader.flush();
    reply.textContent = "Hello wor";
    reader.flush();
    reply.textContent = "Hello world";
    reader.flush();
    reply.textContent = "Hello World!";
    expect(reader.flush()).toBe("Hello World!");
    expect(deltas).toEqual([
      [0, "Hel"],
      [3, "lo wor"],
      [9, "ld"],
      [6, "World!"],
    ]);
  });

  it("ignores replies that existed before the request", () => {
    chatPage();
    const old = document.createElement("div");
    old.setAttribute("data-role", "assistant");
    old.textContent = "old answer";
    document.getElementById("messages")!.appendChild(old);
    const reader = new StreamReader(fastAdapter(), 1, () => undefined);
    expect(reader.currentText()).toBe("");
  });
});

describe("streaming reader with hidden old replies", () => {
  it("reads the newest visible reply, not an old reply the page keeps hidden at the end", () => {
    chatPage();
    const box = document.getElementById("messages")!;
    const add = (text: string, hidden = false): HTMLElement => {
      const el = document.createElement("div");
      el.setAttribute("data-role", "assistant");
      el.textContent = text;
      el.hidden = hidden;
      box.appendChild(el);
      return el;
    };
    add("visible earlier answer");
    add("old hidden answer", true);
    const reader = new StreamReader(fastAdapter(), 1, () => undefined);
    expect(reader.currentText()).toBe(""); // nothing new yet, even though a hidden reply sits last in the page
    const fresh = add("the real answer");
    expect(reader.currentText()).toBe("the real answer");
    fresh.textContent = "the real answer, longer";
    expect(reader.currentText()).toBe("the real answer, longer");
  });
});

describe("streaming reader matched by text", () => {
  const setup = () => {
    chatPage();
    const box = document.getElementById("messages")!;
    const add = (text: string, hidden = false): HTMLElement => {
      const el = document.createElement("div");
      el.setAttribute("data-role", "assistant");
      el.textContent = text;
      el.hidden = hidden;
      box.appendChild(el);
      return el;
    };
    return { box, add };
  };

  it("finds the new reply even when the whole transcript is hidden while the page works", () => {
    const { box, add } = setup();
    add("first answer");
    const adapter = fastAdapter();
    const baseline = StreamReader.snapshot(adapter);
    const reader = new StreamReader(adapter, 1, () => undefined, baseline);
    expect(reader.currentText()).toBe("");
    add("second answer");
    box.hidden = true; // the page hides the transcript behind a panel
    expect(reader.currentText()).toBe("second answer");
  });

  it("ignores old hidden replies kept at the end of the page", () => {
    const { add } = setup();
    add("shown old answer");
    add("hidden old answer", true);
    const adapter = fastAdapter();
    const reader = new StreamReader(adapter, 1, () => undefined, StreamReader.snapshot(adapter));
    expect(reader.currentText()).toBe("");
    add("fresh answer");
    expect(reader.currentText()).toBe("fresh answer");
  });
});

describe("completion detection", () => {
  const probe = (overrides: Partial<Parameters<typeof waitForCompletion>[1]> = {}) => ({
    text: () => "done",
    generating: () => false,
    check: () => "ok" as const,
    cancelled: () => false,
    ...overrides,
  });

  it("completes when not generating and the text is stable for stable_ms", async () => {
    const t0 = Date.now();
    await expect(waitForCompletion(fastAdapter(), probe(), { tickMs: 20 })).resolves.toBe("done");
    expect(Date.now() - t0).toBeGreaterThanOrEqual(150);
  });

  it("gives up as uncertain when a resumed request never shows any answer", async () => {
    await expect(
      waitForCompletion(fastAdapter(), probe({ text: () => "" }), { tickMs: 20, noReplyMs: 100, timeoutMs: 5000 }),
    ).rejects.toMatchObject({ code: "UNCERTAIN_SUBMISSION" });
  });

  it("does not complete while the generating indicator is visible", async () => {
    let generating = true;
    setTimeout(() => (generating = false), 300);
    const t0 = Date.now();
    await waitForCompletion(fastAdapter(), probe({ generating: () => generating }), { tickMs: 20 });
    expect(Date.now() - t0).toBeGreaterThanOrEqual(400);
  });

  it("fails with GENERATION_TIMEOUT", async () => {
    await expect(waitForCompletion(fastAdapter(), probe({ generating: () => true }), { tickMs: 20, timeoutMs: 300 })).rejects.toMatchObject({
      code: "GENERATION_TIMEOUT",
    });
  });

  it("pauses the timeout while a human handles the page", async () => {
    let blocked = true;
    setTimeout(() => (blocked = false), 500);
    await expect(
      waitForCompletion(fastAdapter(), probe({ check: () => (blocked ? "blocked" : "ok") }), { tickMs: 20, timeoutMs: 300 }),
    ).resolves.toBe("done");
  });

  it("aborts on a reported error", async () => {
    const err = new NexusError("RATE_LIMITED", "limited");
    await expect(waitForCompletion(fastAdapter(), probe({ check: () => err }), { tickMs: 20 })).rejects.toBe(err);
  });
});

describe("page conditions", () => {
  it("ignores a human-check widget that is parked hidden (a solved or idle reCAPTCHA keeps one in the page)", () => {
    chatPage();
    const overlay = document.createElement("div");
    overlay.id = "human-check";
    overlay.style.visibility = "hidden";
    overlay.style.opacity = "0";
    overlay.innerHTML = "<button>I am human</button>";
    document.body.appendChild(overlay);
    expect(detectCondition(fastAdapter()).condition).toBe("ok");
    overlay.style.visibility = "visible";
    overlay.style.opacity = "1";
    expect(detectCondition(fastAdapter()).condition).toBe("waiting_for_user");
  });

  it("detects a human check by selector and does not solve it", () => {
    chatPage();
    const overlay = document.createElement("div");
    overlay.id = "human-check";
    overlay.innerHTML = "<button>I am human</button>";
    document.body.appendChild(overlay);
    expect(detectCondition(fastAdapter()).condition).toBe("waiting_for_user");
    expect(document.getElementById("human-check")).not.toBeNull();
  });

  it("detects session expiry and rate limits by phrase", () => {
    chatPage();
    document.getElementById("banners")!.textContent = "Your session has expired. Please sign in again.";
    expect(detectCondition(fastAdapter()).condition).toBe("session_expired");
    document.getElementById("banners")!.textContent = "Too many requests. Please slow down.";
    expect(detectCondition(fastAdapter()).condition).toBe("rate_limited");
  });

  it("ignores phrases inside the conversation itself", () => {
    chatPage();
    const msg = document.createElement("div");
    msg.setAttribute("data-role", "user");
    msg.textContent = "what does 'verify you are human' mean?";
    document.getElementById("messages")!.appendChild(msg);
    expect(detectCondition(fastAdapter()).condition).toBe("ok");
  });

  it("computes agent states in priority order", () => {
    chatPage();
    const a = fastAdapter();
    const mon = { lastBusyAt: 0, submittedAt: 0 };
    expect(computeAgentState(a, mon, "ok", 1000)).toBe("ready");
    expect(computeAgentState(a, mon, "waiting_for_user", 1000)).toBe("needs_human");
    const pr = document.createElement("button");
    pr.id = "create-pr";
    document.body.appendChild(pr);
    expect(computeAgentState(a, mon, "ok", 1000)).toBe("pr_ready");
    pr.remove();
    const keep = document.createElement("button");
    keep.id = "keep-working";
    document.body.appendChild(keep);
    expect(computeAgentState(a, mon, "ok", 1000)).toBe("keep_working_visible");
    const limit = document.createElement("p");
    limit.setAttribute("data-tool-limit", "");
    document.body.appendChild(limit);
    expect(computeAgentState(a, mon, "ok", 1000)).toBe("tool_call_limit");
  });
});
