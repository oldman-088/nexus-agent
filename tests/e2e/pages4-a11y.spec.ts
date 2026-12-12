import { mkdirSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { ROOT } from "./bridge";
import { backendOf, expect, openApp, test } from "./fixtures";

const SHOTS = (process.env.NEXUS_E2E_SHOTS ?? join(ROOT, "docs", "screenshots"));
mkdirSync(SHOTS, { recursive: true });

async function check(app: Page, name: string, lang: "ar" | "en"): Promise<void> {
  await expect(app.locator("html")).toHaveAttribute("dir", lang === "ar" ? "rtl" : "ltr");
  const results = await new AxeBuilder({ page: app }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`);
  expect(summary, `axe on ${name} (${lang})`).toEqual([]);
  await app.screenshot({ path: join(SHOTS, `p4-${name}-${lang}.png`), fullPage: true });
}

test("Workflow screens in Arabic (RTL) and English (LTR): axe, direction, screenshots", async ({ context, bridge }) => {
  test.setTimeout(180_000);
  const backend = backendOf(bridge);
  const templates = (await backend.api<{ templates: Array<{ key: string; definition: unknown }> }>("/workflow-templates")).data.templates;
  const gate = templates.find((x) => x.key === "approval_gate");
  const wf = (await backend.api<{ id: string }>("/workflows", { method: "POST", body: { name: "Approval gate", definition: gate?.definition } })).data;
  for (const lang of ["ar", "en"] as const) {
    const app = await openApp(context, bridge, { language: lang, route: "/workflows" });
    await expect(app.getByTestId("workflow-list")).toBeVisible();
    await expect(app.getByTestId("template-gallery").locator("li")).toHaveCount(4);
    await check(app, "workflows", lang);
    await app.goto(`http://127.0.0.1:4173/#/workflows/${wf.id}`);
    await expect(app.locator(".react-flow__node")).toHaveCount(5);
    await app.getByTestId("node-review").click();
    await app.getByTestId("test-input").fill("2+2");
    await app.getByTestId("test-run").click();
    await expect(app.getByTestId("test-approval")).toBeVisible();
    await expect(app.getByTestId("node-review")).toHaveAttribute("data-status", "waiting");
    await check(app, "studio-waiting", lang);
    await app.getByTestId("node-calc").click({ button: "right" });
    await expect(app.getByTestId("context-menu")).toBeVisible();
    await app.keyboard.press("Escape");
    await expect(app.getByTestId("context-menu")).toHaveCount(0);
    await app.getByTestId("test-reject").click();
    await expect(app.getByTestId("test-status")).toHaveAttribute("data-status", "completed");
    await app.close();
  }
});
