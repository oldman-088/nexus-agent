import { afterEach, describe, expect, it } from "vitest";
import { runCommand } from "../src/core/agentCommands";
import { handlePrompt } from "../src/core/requestManager";
import { storage } from "../src/core/storage";
import { chatPage, context, fakeProvider, fastAdapter, results } from "./helpers";

const hooks = { onSubmitted: () => undefined, stopActive: () => undefined };

afterEach(() => {
  document.body.innerHTML = "";
  sessionStorage.clear();
});

describe("prompt handling", () => {
  it("submits through the visible UI, streams deltas and reports the normalized result", async () => {
    chatPage();
    let received = "";
    fakeProvider((text, p) => {
      received = text;
      p.respond("Hello from the provider");
    });
    const { ctx, sent } = context(fastAdapter());
    await handlePrompt(ctx, { requestId: "req_1", cancelled: false }, "Hi there", 2000);
    expect(received).toBe("Hi there");
    const deltas = sent.filter((m) => m.type === "delta");
    expect(deltas.length).toBeGreaterThan(0);
    expect(results(sent)).toEqual([{ type: "result", request_id: "req_1", ok: true, content: "Hello from the provider" }]);
    expect(storage.inflight()).toBeNull();
  });

  it("records the in-flight request while running (for UNCERTAIN_SUBMISSION after a reload)", async () => {
    chatPage();
    let seen: string | null = null;
    fakeProvider((_t, p) => {
      seen = storage.inflight();
      p.respond("ok");
    });
    const { ctx } = context(fastAdapter());
    await handlePrompt(ctx, { requestId: "req_9", cancelled: false }, "x", 2000);
    expect(seen).toBe("req_9");
    expect(storage.inflight()).toBeNull();
  });

  it("SELECTOR_NOT_FOUND when the input is missing (layout change)", async () => {
    chatPage();
    document.getElementById("composer")!.id = "composer-v2";
    const { ctx, sent } = context(fastAdapter());
    await handlePrompt(ctx, { requestId: "r", cancelled: false }, "x", 2000);
    expect(results(sent)[0]!.error!.code).toBe("SELECTOR_NOT_FOUND");
  });

  it("SEND_FAILED when the page ignores the send", async () => {
    chatPage();
    const form = document.getElementById("form")!;
    form.addEventListener("submit", (ev) => ev.preventDefault()); // swallows the message, keeps the text
    const { ctx, sent } = context(fastAdapter());
    await handlePrompt(ctx, { requestId: "r", cancelled: false }, "x", 2000);
    expect(results(sent)[0]!.error!.code).toBe("SEND_FAILED");
  });

  it("GENERATION_TIMEOUT when the reply never completes", async () => {
    chatPage();
    fakeProvider((_t, p) => p.respond("never finishes", { stall: true }));
    const { ctx, sent } = context(fastAdapter());
    await handlePrompt(ctx, { requestId: "r", cancelled: false }, "x", 500);
    expect(results(sent)[0]!.error!.code).toBe("GENERATION_TIMEOUT");
  });

  it("SESSION_EXPIRED when the page says so", async () => {
    chatPage();
    fakeProvider(() => {
      const b = document.createElement("div");
      b.id = "session-expired";
      b.textContent = "Your session has expired.";
      document.getElementById("banners")!.appendChild(b);
    });
    const { ctx, sent } = context(fastAdapter());
    await handlePrompt(ctx, { requestId: "r", cancelled: false }, "x", 2000);
    expect(results(sent)[0]!.error!.code).toBe("SESSION_EXPIRED");
  });

  it("RATE_LIMITED when the page shows a rate limit", async () => {
    chatPage();
    fakeProvider(() => {
      const b = document.createElement("div");
      b.className = "rate-limit";
      b.textContent = "Too many requests.";
      document.getElementById("banners")!.appendChild(b);
    });
    const { ctx, sent } = context(fastAdapter());
    await handlePrompt(ctx, { requestId: "r", cancelled: false }, "x", 2000);
    expect(results(sent)[0]!.error!.code).toBe("RATE_LIMITED");
  });

  it("PROVIDER_ERROR when the page shows an error message", async () => {
    chatPage();
    fakeProvider(() => {
      const b = document.createElement("div");
      b.className = "error-banner";
      b.textContent = "Something went wrong.";
      document.getElementById("banners")!.appendChild(b);
    });
    const { ctx, sent } = context(fastAdapter());
    await handlePrompt(ctx, { requestId: "r", cancelled: false }, "x", 2000);
    expect(results(sent)[0]!.error!.code).toBe("PROVIDER_ERROR");
  });

  it("TOOL_CALL_LIMIT on a chat page that shows the limit notice", async () => {
    chatPage();
    const a = fastAdapter();
    delete a.selectors.agent_marker;
    const notice = document.createElement("p");
    notice.setAttribute("data-tool-limit", "");
    document.body.appendChild(notice);
    const { ctx, sent } = context(a);
    await handlePrompt(ctx, { requestId: "r", cancelled: false }, "x", 2000);
    expect(results(sent)[0]!.error!.code).toBe("TOOL_CALL_LIMIT");
  });

  it("waits for the human during a verification, then completes", async () => {
    chatPage();
    fakeProvider((_t, p) => {
      const overlay = document.createElement("div");
      overlay.id = "human-check";
      document.body.appendChild(overlay);
      setTimeout(() => {
        overlay.remove(); // the human solved it in the real page
        p.respond("after the check");
      }, 400);
    });
    const { ctx, sent } = context(fastAdapter());
    await handlePrompt(ctx, { requestId: "r", cancelled: false }, "x", 2000);
    expect(results(sent)[0]).toMatchObject({ ok: true, content: "after the check" });
  });
});

describe("agent commands", () => {
  function agentPage(): void {
    chatPage();
    document.body.insertAdjacentHTML(
      "beforeend",
      `<div data-agent-mode></div><select id="repo"><option value="acme/web">acme/web</option></select>
       <button id="keep-working" hidden>Keep working</button><button id="create-pr" hidden>Create PR</button><a id="pr-link" hidden></a>
       <button id="new-session">New</button><div id="feedback"><button id="feedback-close">Close</button></div>`,
    );
  }

  it("USER_ACTION_REQUIRED for a non-read-only command while a human check is visible", async () => {
    agentPage();
    const overlay = document.createElement("div");
    overlay.id = "human-check";
    document.body.appendChild(overlay);
    const { ctx } = context(fastAdapter());
    await expect(runCommand(ctx, { requestId: "r", cancelled: false }, "keep_working", {}, hooks)).rejects.toMatchObject({
      code: "USER_ACTION_REQUIRED",
    });
    // Read-only commands still run.
    await expect(runCommand(ctx, { requestId: "r", cancelled: false }, "read_last_reply", {}, hooks)).resolves.toMatchObject({ found: false });
  });

  it("read_last_reply names the question it answers, and never reports an older answer", async () => {
    agentPage();
    const a = fastAdapter();
    const read = (): Promise<unknown> => runCommand(context(a).ctx, { requestId: "r", cancelled: false }, "read_last_reply", {}, hooks);
    const messages = document.getElementById("messages")!;
    messages.innerHTML = `<div data-role="user">first question</div><div data-role="assistant">first answer</div>`;
    await expect(read()).resolves.toMatchObject({ found: true, text: "first answer", question: "first question", generating: false });
    messages.insertAdjacentHTML("beforeend", `<div data-role="user">second question</div>`);
    await expect(read()).resolves.toMatchObject({ found: false, question: "second question" });
  });

  it("select_repo, keep_working, create_pr and close_feedback through visible buttons", async () => {
    agentPage();
    const { ctx } = context(fastAdapter());
    const a = { requestId: "r", cancelled: false };
    await expect(runCommand(ctx, a, "select_repo", { repo: "acme/web" }, hooks)).resolves.toEqual({ repo: "acme/web" });
    await expect(runCommand(ctx, a, "select_repo", { repo: "acme/other" }, hooks)).rejects.toMatchObject({ code: "COMMAND_FAILED" });
    await expect(runCommand(ctx, a, "keep_working", {}, hooks)).rejects.toMatchObject({ code: "COMMAND_FAILED" });
    const keep = document.getElementById("keep-working")!;
    keep.hidden = false;
    let kept = false;
    keep.addEventListener("click", () => (kept = true));
    await runCommand(ctx, a, "keep_working", {}, hooks);
    expect(kept).toBe(true);
    const pr = document.getElementById("create-pr")!;
    pr.hidden = false;
    pr.addEventListener("click", () => {
      const link = document.getElementById("pr-link") as HTMLAnchorElement;
      link.href = "http://127.0.0.1:4500/pr/1";
      link.textContent = "PR #1";
      link.hidden = false;
    });
    await expect(runCommand(ctx, a, "create_pr", {}, hooks)).resolves.toMatchObject({ clicked: true, pr_url: "http://127.0.0.1:4500/pr/1" });
    await expect(runCommand(ctx, a, "close_feedback", {}, hooks)).resolves.toEqual({ closed: true });
  });

  it("selector_test reports each selector", async () => {
    agentPage();
    const { ctx } = context(fastAdapter());
    const report = await runCommand(ctx, { requestId: "r", cancelled: false }, "selector_test", { highlight: false }, hooks);
    expect(report.passed).toBe(true);
    const selectors = report.selectors as Record<string, { visible: number }>;
    expect(selectors.input!.visible).toBe(1);
    expect(selectors.keep_working!.visible).toBe(0);
  });
});
