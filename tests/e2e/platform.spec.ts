import { type ChildProcess, spawn } from "node:child_process";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { freePort, ROOT } from "./bridge";
import { backendOf, expect, openApp, test } from "./fixtures";

const SHOTS = (process.env.NEXUS_E2E_SHOTS ?? join(ROOT, "docs", "screenshots"));
mkdirSync(SHOTS, { recursive: true });
const APPURL = "http://127.0.0.1:4173/#";

const SERVER = `
import sys
from mcp.server.mcpserver import MCPServer
server = MCPServer("demo")

@server.tool()
def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b

server.run("streamable-http", port=int(sys.argv[1]))
`;

async function check(app: Page, name: string, lang: "ar" | "en"): Promise<void> {
  await expect(app.locator("html")).toHaveAttribute("dir", lang === "ar" ? "rtl" : "ltr");
  const results = await new AxeBuilder({ page: app }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`);
  expect(summary, `axe on ${name} (${lang})`).toEqual([]);
  await app.screenshot({ path: join(SHOTS, `p6-${name}-${lang}.png`), fullPage: true });
}

let mcp: ChildProcess | null = null;
test.afterEach(() => {
  mcp?.kill("SIGKILL");
  mcp = null;
});

test("knowledge, memory, MCP, schedules, observability, audit and notifications through the UI", async ({ context, bridge }) => {
  test.setTimeout(240_000);
  const backend = backendOf(bridge);
  const port = await freePort();
  mcp = spawn(join(ROOT, ".venv/bin/python"), ["-c", SERVER, String(port)], { stdio: "ignore" });
  const app = await openApp(context, bridge, { language: "en", route: "/knowledge" });

  // knowledge: create, add a document, search with a citation
  await app.getByTestId("kb-name").fill("Handbook");
  await app.getByTestId("kb-create").click();
  await app.getByTestId("kb-file").setInputFiles({ name: "rules.md", mimeType: "text/markdown", buffer: Buffer.from("Vacation requests need two weeks notice.") });
  await expect(app.getByTestId("kb-doc-name")).toHaveValue("rules.md");
  await app.getByTestId("kb-add").click();
  await expect(app.getByTestId("kb-documents")).toContainText("rules.md");
  await app.getByTestId("kb-query").fill("vacation notice");
  await app.getByTestId("kb-search").click();
  await expect(app.getByTestId("citation")).toContainText("rules.md");

  // memory: add, search, delete; retention
  await app.goto(`${APPURL}/memory`);
  await app.getByTestId("memory-content").fill("The office opens at nine");
  await app.getByTestId("memory-add").click();
  await expect(app.getByTestId("memory-list")).toContainText("office opens");
  await app.getByTestId("memory-query").fill("office");
  await app.getByTestId("memory-search").click();
  await expect(app.getByTestId("memory-list")).toContainText("office opens");
  await app.getByTestId("retention-organization").fill("30");
  await app.getByTestId("retention-save").click();

  // MCP: register a real HTTP server and use the playground
  await app.goto(`${APPURL}/mcp`);
  await expect(async () => expect((await fetch(`http://127.0.0.1:${port}/mcp`)).status).toBeGreaterThan(0)).toPass({ timeout: 20_000 });
  await app.getByTestId("mcp-name").fill("Math");
  await app.getByTestId("mcp-slug").fill("math");
  await app.getByTestId("mcp-url").fill(`http://127.0.0.1:${port}/mcp`);
  await app.getByTestId("mcp-add").click();
  await expect(app.getByTestId("mcp-status")).toHaveAttribute("data-status", "ok", { timeout: 30_000 });
  await app.getByTestId("mcp-playground").click();
  await app.getByTestId("mcp-choice").selectOption("tool|add");
  await app.getByTestId("mcp-args").fill('{"a": 40, "b": 2}');
  await app.getByTestId("mcp-run").click();
  await expect(app.getByTestId("mcp-output")).toHaveText("42");

  // schedules: a one-time run of a published workflow that fails, then notifies
  const definition = {
    schema_version: 1,
    nodes: [{ id: "start", type: "start", config: {} }, { id: "c", type: "tool", config: { tool: "calculator", arguments: { expression: "{{input}}" } } }, { id: "e", type: "end", config: {} }],
    edges: [{ id: "a", source: "start", target: "c" }, { id: "b", source: "c", target: "e" }],
  };
  const wf = (await backend.api<{ id: string }>("/workflows", { method: "POST", body: { name: "Sum", definition } })).data;
  await backend.api(`/workflows/${wf.id}/publish`, { method: "POST", body: {} });
  await app.goto(`${APPURL}/schedules`);
  await app.getByTestId("schedule-name").fill("Nightly sum");
  await app.getByTestId("schedule-target").selectOption(wf.id);
  await app.getByTestId("schedule-input").fill("not a sum");
  await app.getByTestId("schedule-kind").selectOption("once");
  const soon = new Date(Date.now() + 65_000);
  const local = new Date(soon.getTime() - soon.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
  await app.getByTestId("schedule-start").fill(local);
  await app.getByTestId("schedule-create").click();
  await expect(app.getByTestId("schedule-list")).toContainText("Nightly sum");
  await expect(app.getByTestId("calendar")).toContainText("Nightly sum");
  await expect(app.getByTestId("notification-count")).toHaveText("1", { timeout: 90_000 });
  await app.getByTestId("notification-bell").click();
  await expect(app.getByTestId("notification-list")).toContainText("Nightly sum failed");
  await app.keyboard.press("Escape");
  await expect(app.getByTestId("notification-count")).toHaveCount(0);

  await app.goto(`${APPURL}/observability`);
  await expect(app.getByTestId("metric-runs")).toHaveText("1");
  await expect(app.getByTestId("tool-table")).toContainText("calculator");
  await app.goto(`${APPURL}/audit`);
  await expect(app.getByTestId("audit-table")).toContainText("schedule.create");
  await app.getByTestId("audit-filter").fill("mcp.playground");
  await expect(app.getByTestId("audit-table").locator("tbody tr")).toHaveCount(1);
  await app.close();

  for (const lang of ["ar", "en"] as const) {
    const page = await openApp(context, bridge, { language: lang, route: "/knowledge" });
    for (const [name, route, ready] of [["knowledge", "/knowledge", "kb-documents"], ["memory", "/memory", "memory-list"], ["mcp", "/mcp", "mcp-server"], ["schedules", "/schedules", "schedule-list"], ["observability", "/observability", "metric-runs"], ["audit", "/audit", "audit-table"], ["agent-form", "/agents/new", "blocked-terms"]] as const) {
      await page.goto(`${APPURL}${route}`);
      await expect(page.getByTestId(ready)).toBeVisible();
      await check(page, name, lang);
    }
    await page.close();
  }
});
