import { mkdirSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { ROOT } from "./bridge";
import { backendOf, expect, installUserscript, openApp, openPairedProvider, test } from "./fixtures";

const SHOTS = (process.env.NEXUS_E2E_SHOTS ?? join(ROOT, "docs", "screenshots"));
mkdirSync(SHOTS, { recursive: true });

// Every main Phase 2 page, in Arabic (RTL) and English (LTR): direction, accessibility (axe) and a screenshot.
test("main pages: RTL and LTR screenshots, axe, direction", async ({ context, bridge }) => {
  test.setTimeout(240_000);
  await installUserscript(context, bridge);
  const { tabId } = await openPairedProvider(context, bridge);
  const backend = backendOf(bridge);

  const conn = (await backend.api<{ id: string }>("/connections", { method: "POST", body: { kind: "browser_session", name: "Mock tab", config: { tab_id: tabId } } })).data;
  const agent = (
    await backend.api<{ id: string }>("/agents", {
      method: "POST",
      body: { name: "Helper", description: "Answers short questions", role: "Assistant", goal: "Help", connection_id: conn.id, tools: ["calculator", "http_get"], tool_config: { http_get: { allowed_hosts: ["127.0.0.1:4500"] } } },
    })
  ).data;
  const conversation = (await backend.api<{ id: string }>("/conversations", { method: "POST", body: { agent_id: agent.id } })).data;
  const run = (await backend.api<{ run: { id: string } }>(`/conversations/${conversation.id}/messages`, { method: "POST", body: { text: "what is 6*7?" } })).data.run;
  await expect
    .poll(async () => (await backend.api<{ run: { status: string } }>(`/runs/${run.id}`)).data.run.status, { timeout: 60_000 })
    .toBe("completed");

  const pages: Array<[string, string]> = [
    ["dashboard", "/"],
    ["agents", "/agents"],
    ["agent-form", `/agents/${agent.id}`],
    ["chat", `/chat?agent=${agent.id}&c=${conversation.id}`],
    ["runs", "/runs"],
    ["run-timeline", `/runs/${run.id}`],
    ["approvals", "/approvals"],
    ["settings", "/settings"],
  ];

  for (const language of ["ar", "en"] as const) {
    const app = await openApp(context, bridge, { language, route: "/" });
    for (const [name, route] of pages) {
      await app.goto(`http://127.0.0.1:4173/#${route}`);
      await expect(app.locator("main h1").first()).toBeVisible({ timeout: 20_000 });
      if (name === "chat") await expect(app.getByTestId("assistant-message")).toContainText("The result is 42.");
      if (name === "run-timeline") await expect(app.getByTestId("timeline")).toContainText("run.completed");
      await expect(app.locator("html")).toHaveAttribute("dir", language === "ar" ? "rtl" : "ltr");

      const results = await new AxeBuilder({ page: app }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
      const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`);
      expect(summary, `axe on ${name} (${language})`).toEqual([]);
      await app.screenshot({ path: join(SHOTS, `page-${name}-${language}.png`), fullPage: true });
    }
    await app.close();
  }
});
