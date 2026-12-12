import { mkdirSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { ROOT } from "./bridge";
import { backendOf, expect, openApp, test } from "./fixtures";
import { finish, seedTeam, startMission } from "./team";

const SHOTS = (process.env.NEXUS_E2E_SHOTS ?? join(ROOT, "docs", "screenshots"));
mkdirSync(SHOTS, { recursive: true });
const APPURL = "http://127.0.0.1:4173/#";

async function check(app: Page, name: string, lang: "ar" | "en"): Promise<void> {
  await expect(app.locator("html")).toHaveAttribute("dir", lang === "ar" ? "rtl" : "ltr");
  const results = await new AxeBuilder({ page: app }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`);
  expect(summary, `axe on ${name} (${lang})`).toEqual([]);
  await app.screenshot({ path: join(SHOTS, `p3-${name}-${lang}.png`), fullPage: true });
}

test("Phase 3 screens in Arabic (RTL) and English (LTR): axe, direction, screenshots", async ({ context, bridge }) => {
  test.setTimeout(300_000);
  const backend = backendOf(bridge);
  const seed = await seedTeam(backend, 150);
  const m = await startMission(backend, seed.teamId, "Build a greeting module");
  // Let the crew get busy so the Command Bridge shows real states, then capture it first.
  for (const lang of ["ar", "en"] as const) {
    const app = await openApp(context, bridge, { language: lang, route: `/bridge?mission=${m.id}` });
    await expect(app.locator('[data-testid="station"][data-state="writing"]').first()).toBeVisible({ timeout: 40_000 });
    await expect(app.getByTestId("station")).toHaveCount(4);
    await check(app, "bridge-working", lang);
    await app.close();
  }
  expect(await finish(backend, m.id)).toBe("completed");

  const pages: Array<[string, string]> = [
    ["bridge-done", `/bridge?mission=${m.id}`],
    ["teams", "/teams"],
    ["missions", "/missions"],
    ["mission-overview", `/missions/${m.id}`],
    ["mission-graph", `/missions/${m.id}?tab=tasks`],
    ["mission-board", `/missions/${m.id}?tab=board`],
    ["mission-prs", `/missions/${m.id}?tab=prs`],
    ["mission-flow", `/missions/${m.id}?tab=flow`],
    ["mission-messages", `/missions/${m.id}?tab=messages`],
    ["pull-requests", "/pull-requests"],
    ["org-map", "/org-map"],
  ];
  for (const lang of ["ar", "en"] as const) {
    const app = await openApp(context, bridge, { language: lang, route: "/" });
    for (const [name, route] of pages) {
      await app.goto(`${APPURL}${route}`);
      await expect(app.locator("main h1").first()).toBeVisible({ timeout: 20_000 });
      if (name.startsWith("mission-graph") || name === "mission-flow" || name === "org-map") await expect(app.getByTestId("flow-canvas").locator(".react-flow__node").first()).toBeVisible({ timeout: 20_000 });
      if (name === "mission-board") await expect(app.getByTestId("kanban-done").getByTestId("kanban-card")).toHaveCount(3);
      if (name === "mission-prs") await expect(app.getByTestId("pr-row")).toHaveCount(3);
      if (name === "mission-messages") await expect(app.getByTestId("messages")).toBeVisible();
      if (name === "bridge-done") await expect(app.getByTestId("bridge")).toHaveAttribute("data-phase", "done");
      await check(app, name, lang);
    }
    // A pull request dialog (diff stays left-to-right inside the RTL page) and the Focus view.
    await app.goto(`${APPURL}/missions/${m.id}?tab=prs`);
    await app.getByTestId("pr-row").first().getByRole("button").click();
    await expect(app.getByTestId("pr-diff")).toContainText("diff --git");
    await check(app, "pr-dialog", lang);
    await app.keyboard.press("Escape");
    await app.goto(`${APPURL}/bridge?mission=${m.id}`);
    await app.getByTestId("station").first().click();
    await expect(app.getByTestId("focus-dialog")).toBeVisible();
    await check(app, "focus-dialog", lang);
    await app.close();
  }

  // The emergency-stop banner is part of the shell: check it too.
  const app = await openApp(context, bridge, { language: "en", route: "/missions" });
  await backend.api("/system/emergency-stop", { method: "POST", body: { engaged: true, reason: "screenshot" } });
  await app.reload();
  await expect(app.getByTestId("emergency-banner")).toBeVisible();
  await check(app, "emergency-banner", "en");
  await backend.api("/system/emergency-stop", { method: "POST", body: { engaged: false } });
});
