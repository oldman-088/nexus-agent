import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { Page } from "@playwright/test";
import { backendOf, expect, openApp, test } from "./fixtures";
import type { TestBackend } from "./backend";
import { ROOT } from "./bridge";

type Lang = "ar" | "en";
const APPURL = "http://127.0.0.1:4173/#";

function tr(lang: Lang, key: string): string {
  const data = JSON.parse(readFileSync(join(ROOT, "apps/web/src/i18n/locales", `${lang}.json`), "utf8")) as Record<string, unknown>;
  const value = key.split(".").reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], data);
  if (typeof value !== "string") throw new Error(`missing translation ${lang}:${key}`);
  return value;
}

async function agents(backend: TestBackend, connectionId: string): Promise<string[]> {
  const ids: string[] = [];
  for (const [name, color] of [["Planner", "#a78bfa"], ["Coder A", "#34d399"], ["Coder B", "#38bdf8"], ["Reviewer", "#f59e0b"]] as const) {
    const r = await backend.api<{ id: string }>("/agents", { method: "POST", body: { name, role: name, avatar_color: color, connection_id: connectionId } });
    ids.push(r.data.id);
  }
  return ids;
}

async function addDemoConnection(app: Page, lang: Lang, delay = 40): Promise<void> {
  await app.goto(`${APPURL}/connections`);
  await app.getByTestId("add-connection").click();
  const dialog = app.getByTestId("add-connection-dialog");
  await dialog.getByTestId("conn-kind").selectOption("custom");
  await dialog.getByTestId("conn-name").fill("Demo model");
  await dialog.getByLabel(tr(lang, "platform.demoDelay")).fill(String(delay));
  await dialog.getByTestId("conn-create").click();
  await expect(app.getByTestId("platform-connection").filter({ hasText: "Demo model" })).toBeVisible();
  await expect(app.getByTestId("platform-connection").filter({ hasText: "Demo model" })).toContainText(tr(lang, "platform.health.ok"));
}

async function buildTeamInUi(app: Page, lang: Lang): Promise<void> {
  await app.goto(`${APPURL}/teams`);
  await app.getByTestId("new-team").click();
  const form = app.getByTestId("team-form");
  await form.getByTestId("team-name").fill("Dev team");
  await form.getByTestId("team-pattern").selectOption("hierarchical");
  await expect(form.getByRole("list", { name: tr(lang, "teams.readiness") })).toContainText(tr(lang, "teams.needManager"));
  for (let i = 0; i < 4; i++) await form.getByTestId("add-member").click();
  const roles = ["manager", "coder", "coder", "reviewer"];
  for (let i = 0; i < 4; i++) await form.getByTestId(`member-role-${i}`).fill(roles[i]!);
  await expect(form.getByTestId("member-row")).toHaveCount(4);
  await form.getByTestId("team-save").click();
  await expect(app.getByTestId("team-list")).toContainText("Dev team");
  await expect(app.getByTestId("team-list")).toContainText(tr(lang, "teams.ready"));
}

for (const lang of ["en", "ar"] as const) {
  test(`team mission through the UI (${lang}): plan approval, parallel tasks, forced failure → retry → replan, reviewed PRs merged after approval, Command Bridge live`, async ({ context, bridge }) => {
    test.setTimeout(240_000);
    const backend = backendOf(bridge);
    const app = await openApp(context, bridge, { language: lang, route: "/connections" });
    await addDemoConnection(app, lang);
    const connection = (await backend.api<{ connections: Array<{ id: string }> }>("/connections")).data.connections[0]!;
    await agents(backend, connection.id);
    await app.reload(); // the agents were made behind the page's back, through the API
    await buildTeamInUi(app, lang);

    // ---- Mission with a task that always fails (it must be retried, then replanned around).
    await app.goto(`${APPURL}/missions`);
    await app.getByTestId("new-mission").click();
    const form = app.getByTestId("mission-form");
    await form.getByTestId("mission-title").fill("Greeter");
    await form.getByTestId("mission-objective").fill("Build a greeting module [fail-always]");
    await form.getByTestId("mission-create").click();
    await expect(app.getByTestId("mission-heading")).toHaveText("Greeter");

    // ---- The plan must be approved by the owner first; nothing runs before.
    await expect(app.getByTestId("plan-approval")).toBeVisible({ timeout: 30_000 });
    await expect(app.getByTestId("mission-status")).toHaveAttribute("data-status", "awaiting_plan_approval");
    await app.getByRole("tab", { name: tr(lang, "missions.tab.tasks") }).click();
    await expect(app.getByTestId("flow-canvas").locator(".react-flow__node")).toHaveCount(3);
    await app.getByRole("tab", { name: tr(lang, "missions.tab.overview") }).click();
    await app.getByTestId("approve-plan").click();

    // ---- Watch the Command Bridge while it works.
    await app.goto(`${APPURL}/bridge`);
    await expect(app.getByTestId("bridge")).toBeVisible();
    await expect(app.getByTestId("station")).toHaveCount(4);
    await expect(app.getByTestId("hud-mission")).toHaveText("Greeter");
    await expect(app.locator('[data-testid="station"][data-state="writing"]').first()).toBeVisible({ timeout: 30_000 });
    await expect(app.getByTestId("stage-lights").locator('[data-lit="true"]')).toHaveCount(1);
    await expect(app.locator('[data-testid="station"][data-state="writing"] [data-testid="station-screen"]').first()).not.toHaveText(tr(lang, "bridge.screenIdle"));

    // The owner decides from the Command Bridge console: merge approvals and, after the forced failure was
    // retried, the replacement plan. (A replan starts once running tasks finish, and those may wait for a merge approval.)
    const deadline = Date.now() + 150_000;
    let approvedInUi = 0;
    let sawReplanNeedsYou = false;
    let sawMergeNeedsYou = false;
    while (Date.now() < deadline) {
      const status = (await backend.api<{ missions: Array<{ status: string }> }>("/missions")).data.missions[0]?.status;
      if (status === "completed") break;
      const planButton = app.getByTestId("console-plan-approve");
      if (await planButton.isVisible().catch(() => false)) {
        await expect(app.locator('[data-testid="station"][data-role="manager"]')).toHaveAttribute("data-state", "needs_human");
        sawReplanNeedsYou = true;
        await planButton.click();
        await app.waitForTimeout(300);
        continue;
      }
      const button = app.getByTestId("console-approvals").getByTestId("approve").first();
      if (await button.isVisible().catch(() => false)) {
        // The mission moves on its own clock: the last decided button can linger one pass after nobody is waiting.
        sawMergeNeedsYou ||= await app.locator('[data-testid="station"][data-state="needs_human"]').first().isVisible();
        // The list moves as approvals are decided: a button that went away is looked up again on the next pass.
        if (!(await button.click({ timeout: 3_000 }).then(() => true, () => false))) continue;
        approvedInUi++;
        await app.waitForTimeout(300);
      } else {
        await app.waitForTimeout(250);
      }
    }
    expect(sawReplanNeedsYou).toBe(true);
    expect(sawMergeNeedsYou).toBe(true);
    expect(approvedInUi).toBeGreaterThanOrEqual(3); // one merge approval per PR
    await expect(app.getByTestId("bridge")).toHaveAttribute("data-phase", "done", { timeout: 30_000 });
    await expect(app.locator('[data-testid="station"][data-state="done"]')).toHaveCount(4);

    // ---- The result: tasks, replaced task, PRs reviewed and merged.
    await app.goto(`${APPURL}/missions`);
    await app.getByTestId("mission-list").getByRole("link").first().click();
    await expect(app.getByTestId("mission-status")).toHaveAttribute("data-status", "completed");
    await expect(app.getByTestId("mission-summary")).toContainText("Demo summary");
    await app.getByRole("tab", { name: tr(lang, "missions.tab.board").replace("{{count}}", "") }).click();
    await expect(app.getByTestId("kanban-done").getByTestId("kanban-card")).toHaveCount(3);
    await app.getByRole("tab", { name: /3\)|\(3/ }).click();
    const rows = app.getByTestId("pr-row");
    await expect(rows).toHaveCount(3);
    for (let i = 0; i < 3; i++) await expect(rows.nth(i)).toHaveAttribute("data-status", "merged");
    await rows.first().getByRole("button").click();
    await expect(app.getByTestId("pr-diff")).toContainText("diff --git");
    await expect(app.getByTestId("pr-detail")).toContainText(tr(lang, "prs.verdict.approve"));

    // ---- What really happened (events are the record): retries, replan, parallelism, approvals before merges.
    const m = (await backend.api<{ missions: Array<{ id: string; run_id: string; replans: number }> }>("/missions")).data.missions[0]!;
    expect(m.replans).toBe(1);
    const events = (await backend.api<{ events: Array<{ event_type: string; sequence: number; task_id: string | null; payload: Record<string, unknown> }> }>(`/runs/${m.run_id}/events?limit=3000`)).data.events;
    const fails = events.filter((e) => e.event_type === "task.failed").map((e) => e.payload.will_retry);
    expect(fails).toEqual([true, true, false]);
    expect(events.filter((e) => e.event_type === "plan.proposed")).toHaveLength(2);
    const started = events.filter((e) => e.event_type === "task.started");
    const completed = events.filter((e) => e.event_type === "task.completed");
    expect(started.slice(0, 2).every((s) => s.sequence < completed[0]!.sequence)).toBe(true); // t1 and t2 overlapped
    expect(events.filter((e) => e.event_type === "pr.merged")).toHaveLength(3);
    for (const merged of events.filter((e) => e.event_type === "pr.merged")) {
      const approval = events.filter((e) => e.event_type === "approval.approved").find((a) => a.sequence < merged.sequence);
      expect(approval).toBeTruthy();
    }
  });
}
