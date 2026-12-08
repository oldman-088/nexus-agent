import { mkdirSync } from "node:fs";
import type { Page } from "@playwright/test";
import { backendOf, expect, openApp, test } from "./fixtures";

// Pre-integration page check on demo data only (the built-in demo model; nothing external is contacted).
// For each language it opens the main pages and fails on console errors, page errors, failed API requests,
// a wrong text direction, or sideways scrolling.
const SHOTS = process.env.NEXUS_SHOT_DIR ?? "test-results/pre-integration";

async function visit(app: Page, lang: "ar" | "en", route: string, problems: string[], name: string): Promise<void> {
  await app.goto(`http://127.0.0.1:4173/#${route}`);
  await app.waitForLoadState("networkidle");
  await app.waitForTimeout(800);
  const dir = await app.evaluate(() => document.documentElement.dir);
  if (dir !== (lang === "ar" ? "rtl" : "ltr")) problems.push(`${route}: dir=${dir}`);
  const overflow = await app.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  if (overflow > 2) problems.push(`${route}: horizontal overflow ${overflow}px`);
  mkdirSync(SHOTS, { recursive: true });
  await app.screenshot({ path: `${SHOTS}/${lang}-${name}.png`, fullPage: false });
}

for (const lang of ["ar", "en"] as const) {
  test(`pages on demo data (${lang}): no console errors, no failed requests, right direction`, async ({ context, bridge }) => {
    test.setTimeout(240_000);
    const backend = backendOf(bridge);
    const conn = await backend.api<{ id: string }>("/connections", { method: "POST", body: { kind: "custom", name: "Demo model", config: { engine: "demo", delay_ms: 30 } } });
    const members: Array<{ agent_id: string; role: string; capabilities: string[] }> = [];
    for (const [name, role] of [["Planner", "manager"], ["Lead", "leader"], ["Coder A", "coder"], ["Coder B", "coder"], ["Reviewer", "reviewer"]] as const) {
      const a = await backend.api<{ id: string }>("/agents", { method: "POST", body: { name, role: name, connection_id: conn.data.id, tools: ["calculator"] } });
      members.push({ agent_id: a.data.id, role, capabilities: [] });
    }
    const team = await backend.api<{ id: string }>("/teams", { method: "POST", body: { name: "Dev team", pattern: "hierarchical", limits: {}, members } });
    const mission = await backend.api<{ id: string }>("/missions", { method: "POST", body: { team_id: team.data.id, title: "Greeter", objective: "Build a greeting module", auto_approve_plan: true } });
    for (let i = 0; i < 100; i++) {
      const m = await backend.api<{ mission: { status: string } }>(`/missions/${mission.data.id}`);
      if (["completed", "failed"].includes(m.data.mission.status)) break;
      const approvals = await backend.api<{ approvals: Array<{ id: string; status: string }> }>("/approvals");
      for (const ap of approvals.data.approvals ?? []) if (ap.status === "pending") await backend.api(`/approvals/${ap.id}/approve`, { method: "POST", body: {} });
      await new Promise((r) => setTimeout(r, 600));
    }

    const problems: string[] = [];
    const app = await openApp(context, bridge, { language: lang, route: "/dashboard" });
    app.on("console", (m) => { if (m.type() === "error") problems.push(`console: ${m.text().slice(0, 200)}`); });
    app.on("pageerror", (e) => problems.push(`pageerror: ${String(e).slice(0, 200)}`));
    app.on("response", (r) => { if (r.url().includes("/api/v1/") && r.status() >= 400) problems.push(`HTTP ${r.status()} ${r.url().replace(/^.*\/api\/v1/, "")}`); });
    app.on("requestfailed", (r) => { if (r.url().includes("/api/v1/")) problems.push(`failed ${r.url().replace(/^.*\/api\/v1/, "")}`); });

    const agentId = members[2]!.agent_id;
    for (const [route, name] of [
      ["/dashboard", "dashboard"], ["/providers", "providers"], ["/operations", "operations"], ["/teams", "teams"],
      [`/missions/${mission.data.id}`, "mission"], ["/bridge", "bridge"], [`/agents/${agentId}`, "agent-policy"], ["/approvals", "approvals"],
    ] as const) await visit(app, lang, route, problems, name);

    // manager chat tab and team leaders tab, when present on the mission page
    await app.goto(`http://127.0.0.1:4173/#/missions/${mission.data.id}`);
    for (const tab of await app.getByRole("tab").all()) {
      await tab.click();
      await app.waitForTimeout(400);
    }
    const policy = await app.goto(`http://127.0.0.1:4173/#/agents/${agentId}`).then(() => app.getByTestId("policy-panel"));
    await expect(policy).toBeVisible({ timeout: 15_000 });
    await app.goto("http://127.0.0.1:4173/#/providers");
    await expect(app.getByTestId("providers-page")).toBeVisible();
    await app.goto("http://127.0.0.1:4173/#/operations");
    await expect(app.getByTestId("operations-page")).toBeVisible();
    expect(problems, problems.join("\n")).toEqual([]);
  });
}
