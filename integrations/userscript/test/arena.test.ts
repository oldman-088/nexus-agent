import { beforeEach, describe, expect, it } from "vitest";
import { selectorReport } from "../src/core/agentCommands";
import { firstVisible, isValidSelector, parseSelector, queryAll } from "../src/core/dom";
import { detectCondition } from "../src/core/pageState";
import { loadAdapter } from "./helpers";

describe("text filter in selectors", () => {
  beforeEach(() => {
    document.body.innerHTML = `
      <button id="a">Keep   working</button>
      <button id="b">Keep working now</button>
      <div role="button" id="c">Create PR</div>
      <button id="d">Merge pull request</button>`;
  });

  it("parses plain CSS and CSS with a text filter", () => {
    expect(parseSelector("button")).toEqual({ css: "button", text: null });
    const p = parseSelector("button >> text=/^keep working$/i");
    expect(p?.css).toBe("button");
    expect(p?.text?.test("Keep working")).toBe(true);
  });

  it("rejects a filter without CSS or with a broken regular expression", () => {
    expect(parseSelector(">> text=/x/")).toBeNull();
    expect(parseSelector("button >> text=/(/")).toBeNull();
    expect(isValidSelector("button >> text=/(/")).toBe(false);
    expect(isValidSelector("button >> text=/x/i")).toBe(true);
  });

  it("keeps only elements whose collapsed text matches", () => {
    expect(queryAll("button >> text=/^keep\\s*working$/i").map((e) => e.id)).toEqual(["a"]);
    expect(queryAll("button, [role='button'] >> text=/^create\\s+(pr|pull request)$/i").map((e) => e.id)).toEqual(["c"]);
    expect(queryAll("button >> text=/(/")).toEqual([]);
  });
});

describe("arena adapter", () => {
  it("is off by default, needs the terms confirmation and targets arena.ai only", () => {
    const a = loadAdapter("arena");
    expect(a.enabled).toBe(false);
    expect(a.real_provider).toBe(true);
    expect(a.origins).toEqual(["https://arena.ai"]);
  });

  it("finds the agent buttons by their label and never matches a merge button as Create PR", () => {
    document.body.innerHTML = `
      <form><textarea id="in"></textarea><button type="submit" aria-label="Send">Send</button></form>
      <button id="kw">Keep working</button>
      <button id="merge">Merge pull request</button>`;
    const s = loadAdapter("arena").selectors;
    expect(firstVisible(s.keep_working)?.id).toBe("kw");
    expect(firstVisible(s.create_pr)).toBeNull();
    expect(firstVisible(s.pr_ready)?.id).toBe("merge");
    const report = selectorReport(loadAdapter("arena"), false) as { selectors: Record<string, { valid: boolean }> };
    for (const r of Object.values(report.selectors)) expect(r.valid).toBe(true);
  });

  it("stops on a CAPTCHA frame and on a human-check phrase, and does nothing else", () => {
    const a = loadAdapter("arena");
    document.body.innerHTML = `<iframe src="https://challenges.cloudflare.com/x"></iframe>`;
    expect(detectCondition(a).condition).toBe("waiting_for_user");
    document.body.innerHTML = `<p>Please verify you are human</p>`;
    expect(detectCondition(a).condition).toBe("waiting_for_user");
    document.body.innerHTML = `<p>hello</p>`;
    expect(detectCondition(a).condition).toBe("ok");
  });
});
