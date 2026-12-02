import { afterEach, describe, expect, it } from "vitest";
import { findComposer, setText } from "../src/core/dom";
import { closeFeedback, findFeedbackPanel, recoverComposer, startNewSession } from "../src/core/recovery";
import type { Adapter } from "../src/types";
import { fastAdapter } from "./helpers";

afterEach(() => {
  document.body.innerHTML = "";
});

function adapterWith(patch: Partial<Adapter["selectors"]>): Adapter {
  const a = fastAdapter();
  a.selectors = { ...a.selectors, input: "textarea", feedback_close: undefined, new_session: undefined, ...patch };
  return a;
}

describe("composer helpers", () => {
  it("setText fills a textarea and reports the value", () => {
    document.body.innerHTML = `<textarea id="t"></textarea>`;
    const t = document.getElementById("t") as HTMLTextAreaElement;
    setText(t, "hello");
    expect(t.value).toBe("hello");
  });

  it("findComposer returns the only visible candidate", () => {
    document.body.innerHTML = `<textarea id="a"></textarea><textarea id="b" hidden></textarea>`;
    expect(findComposer("textarea")?.id).toBe("a");
  });
});

describe("feedback panel", () => {
  const page = `<div id="panel"><p>Was this task successful?</p><button>Yes</button><button>No</button><button id="x" aria-label="Close">×</button></div>`;

  it("finds the panel from its text", () => {
    document.body.innerHTML = page;
    expect(findFeedbackPanel()?.id).toBe("panel");
  });

  it("closes it with its close button, never Yes or No, and the composer returns", async () => {
    document.body.innerHTML = page;
    let answered = false;
    for (const b of Array.from(document.querySelectorAll("button"))) {
      if (/^(yes|no)$/i.test(b.textContent ?? "")) b.addEventListener("click", () => (answered = true));
    }
    document.getElementById("x")!.addEventListener("click", () => {
      document.body.innerHTML = `<textarea id="c"></textarea>`;
    });
    expect(await closeFeedback(adapterWith({}), 500)).toBe(true);
    expect(answered).toBe(false);
    expect(document.getElementById("c")).not.toBeNull();
  });
});

describe("new session", () => {
  it("clicks the adapter's new-session button and waits for a composer", async () => {
    document.body.innerHTML = `<button id="new">New session</button>`;
    document.getElementById("new")!.addEventListener("click", () => {
      document.body.innerHTML = `<textarea id="c"></textarea>`;
    });
    expect(await startNewSession(adapterWith({ new_session: "#new" }), 500)).toBe(true);
  });

  it("recoverComposer tries the feedback panel, then a new session", async () => {
    document.body.innerHTML = `<div><p>Was this task successful?</p><button>Yes</button><button>No</button></div><button id="new">New</button>`;
    document.getElementById("new")!.addEventListener("click", () => {
      document.body.innerHTML = `<textarea id="c"></textarea>`;
    });
    const input = await recoverComposer(adapterWith({ new_session: "#new" }), 300);
    expect(input?.id).toBe("c");
  });

  it("returns null when nothing brings the composer back", async () => {
    document.body.innerHTML = `<p>nothing here</p>`;
    expect(await recoverComposer(adapterWith({}), 200)).toBeNull();
  });
});
