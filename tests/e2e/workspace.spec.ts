import { spawnSync } from "node:child_process";
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { ROOT } from "./bridge";
import { backendOf, expect, openApp, test } from "./fixtures";

const SHOTS = (process.env.NEXUS_E2E_SHOTS ?? join(ROOT, "docs", "screenshots"));
mkdirSync(SHOTS, { recursive: true });
const HAS_DOCKER = spawnSync("docker", ["info"]).status === 0;

async function check(app: Page, name: string, lang: "ar" | "en"): Promise<void> {
  await expect(app.locator("html")).toHaveAttribute("dir", lang === "ar" ? "rtl" : "ltr");
  const results = await new AxeBuilder({ page: app }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`);
  expect(summary, `axe on ${name} (${lang})`).toEqual([]);
  await app.screenshot({ path: join(SHOTS, `p5-${name}-${lang}.png`), fullPage: true });
}

for (const lang of ["ar", "en"] as const) {
  test(`an agent writes and runs a script in the sandbox and the artifact is visible in the workspace (${lang})`, async ({ context, bridge }) => {
    test.skip(!HAS_DOCKER, "Docker is not available: the sandbox cannot be tested");
    test.setTimeout(300_000);
    const backend = backendOf(bridge);
    const conn = (await backend.api<{ id: string }>("/connections", { method: "POST", body: { kind: "custom", name: "Demo model", config: { engine: "demo", delay_ms: 5 } } })).data;
    const tools = ["python_exec", "shell", "file_write", "artifact_save", "git_commit", "todo_update"];
    const agent = (await backend.api<{ id: string }>("/agents", { method: "POST", body: { name: "Analyst", tools, connection_id: conn.id, limits: { max_steps: 10, max_tool_calls: 10, timeout_s: 600 } } })).data;
    const app = await openApp(context, bridge, { language: lang, route: `/chat?agent=${agent.id}` });
    await app.getByTestId("composer").fill("Analyse the numbers [sandbox]");
    await app.getByTestId("send").click();
    await expect(app.locator("main")).toContainText("report.md is saved as an artifact", { timeout: 240_000 });

    await app.goto("http://127.0.0.1:4173/#/workspaces");
    await expect(app.getByTestId("workspace-list").getByRole("link")).toHaveCount(1);
    await app.getByTestId("workspace-list").getByRole("link").click();
    await expect(app.getByTestId("terminal")).toContainText("sum = 26");
    await expect(app.getByTestId("git-bar")).toContainText("main");
    await check(app, "workspace-terminal", lang);

    const tab = (n: number) => app.getByRole("tab").nth(n).click();
    await tab(1);
    await app.getByTestId("file-tree").getByRole("button", { name: /analyze\.py/ }).click();
    await expect(app.getByTestId("file-viewer").locator(".view-lines")).toContainText("values");
    await check(app, "workspace-files", lang);
    await tab(2);
    await expect(app.getByTestId("commit-list")).toContainText("Add the analysis script and report");
    await expect(app.getByTestId("history-diff")).toContainText("+Sum: 26");
    await check(app, "workspace-changes", lang);
    await tab(3);
    await expect(app.getByTestId("todo-list").locator('li[data-done="true"]')).toHaveCount(3);
    await check(app, "workspace-planner", lang);
    await tab(4);
    await app.getByTestId("artifact-preview").click();
    await expect(app.getByTestId("artifact-content")).toContainText("Sum: 26");
    const download = app.waitForEvent("download");
    await app.getByTestId("artifact-download").click();
    const file = await (await download).path();
    expect(readFileSync(file, "utf8")).toBe("# Report\n\nSum: 26\n");
    await check(app, "workspace-artifacts", lang);
  });
}
