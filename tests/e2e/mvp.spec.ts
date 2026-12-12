import { readFileSync } from "node:fs";
import { join } from "node:path";
import { APP, backendOf, expect, installUserscript, openApp, openPairedProvider, test } from "./fixtures";
import { OWNER } from "./backend";
import { ROOT } from "./bridge";

type Lang = "ar" | "en";

/** Looks a UI string up in the real locale file, so the test follows the product's wording in each language. */
function tr(lang: Lang, key: string): string {
  const data = JSON.parse(readFileSync(join(ROOT, "apps/web/src/i18n/locales", `${lang}.json`), "utf8")) as Record<string, unknown>;
  const value = key.split(".").reduce<unknown>((o, k) => (o as Record<string, unknown> | undefined)?.[k], data);
  if (typeof value !== "string") throw new Error(`missing translation ${lang}:${key}`);
  return value;
}

const setMode = (mode: string) => (window as unknown as { __mock: { setMode(m: string): void } }).__mock.setMode(mode);

for (const lang of ["ar", "en"] as const) {
  test(`MVP from a fresh start (${lang}): first run → agent with a browser connection → streamed chat → tool call → approval → history after reload`, async ({ context, bridge }) => {
    test.setTimeout(120_000);
    await installUserscript(context, bridge);
    const { page: provider } = await openPairedProvider(context, bridge);
    await provider.evaluate(setMode, "slow"); // the answer arrives in visible chunks

    // ---- 1. First run: create the owner account through the UI.
    const app = await openApp(context, bridge, { language: lang, route: "/", signedIn: false });
    await expect(app.getByTestId("setup-form")).toBeVisible();
    await app.getByLabel(tr(lang, "auth.displayName")).fill(OWNER.display_name);
    await app.getByLabel(tr(lang, "auth.organization")).fill(OWNER.organization_name);
    await app.getByLabel(tr(lang, "auth.email")).fill(OWNER.email);
    await app.getByLabel(tr(lang, "auth.password"), { exact: true }).fill(OWNER.password);
    await app.getByTestId("auth-submit").click();
    await expect(app.getByTestId("setup-form")).toBeHidden(); // home is the chat; the command centre is one click away
    await app.goto(`${APP}/#/dashboard`);
    await expect(app.getByRole("heading", { level: 1, name: tr(lang, "dashboard.title") })).toBeVisible();
    await expect(app.getByTestId("kpi-agents")).toHaveText("0"); // real counts only
    await expect(app.locator("html")).toHaveAttribute("dir", lang === "ar" ? "rtl" : "ltr");

    // ---- 2. Connection Manager: add the paired browser tab (stored in the database).
    await app.goto(`http://127.0.0.1:4173/#/connections`);
    await app.getByTestId("add-connection").click();
    const dialog = app.getByTestId("add-connection-dialog");
    await dialog.getByTestId("conn-name").fill("Mock tab");
    await dialog.getByTestId("conn-tab").selectOption({ index: 1 });
    await dialog.getByTestId("conn-create").click();
    const conn = app.getByTestId("platform-connection").filter({ hasText: "Mock tab" });
    await expect(conn).toBeVisible();
    await expect(conn.getByTestId("capabilities")).toContainText(tr(lang, "platform.cap.usage_reporting")); // capabilities are shown...
    await expect(conn).toContainText(tr(lang, "platform.health.ok")); // ...with the live health

    // ---- 3. Create an agent that may use two tools; http_get always asks first.
    await app.goto(`http://127.0.0.1:4173/#/agents/new`);
    await app.getByTestId("agent-name").fill("Helper");
    await app.getByTestId("choice-arena").click(); // the paired browser tab; picking the card selects its connection
    await app.getByTestId("tool-calculator").check();
    await app.getByTestId("tool-http_get").check();
    await app.getByTestId("allowed-hosts").fill("127.0.0.1:4500");
    await app.getByTestId("agent-save").click();
    await expect(app.getByTestId("agent-list")).toContainText("Helper");

    // ---- 4. Chat: a tool call that needs approval.
    await app.getByTestId("chat-Helper").click();
    await app.getByTestId("composer").fill("fetch http://127.0.0.1:4500/ please");
    await app.getByTestId("send").click();
    const card = app.getByTestId("tool-card").first();
    await expect(card).toHaveAttribute("data-tool", "http_get", { timeout: 30_000 });
    await expect(card).toHaveAttribute("data-status", "waiting_approval");
    await expect(app.getByTestId("approvals-badge")).toHaveText("1"); // the inbox badge in the navigation
    await app.getByTestId("approve").click();

    // ---- 5. The answer streams in (partial text first), then completes.
    await expect(app.getByTestId("assistant-stream")).toBeVisible({ timeout: 45_000 });
    await expect(app.getByTestId("assistant-message")).toBeVisible({ timeout: 45_000 });
    await expect(app.getByTestId("assistant-message")).toContainText("The page says");
    await expect(card).toHaveAttribute("data-status", "completed");
    await expect(card).toContainText("127.0.0.1:4500");
    await expect(app.getByTestId("approvals-badge")).toHaveCount(0);

    // A second turn uses the calculator without asking (no approval flag).
    await provider.evaluate(setMode, "none");
    await app.getByTestId("composer").fill("what is 6*7?");
    await app.getByTestId("send").click();
    await expect(app.getByTestId("assistant-message").last()).toContainText("The result is 42.", { timeout: 45_000 });
    await expect(app.getByTestId("tool-card").last()).toHaveAttribute("data-tool", "calculator");

    // ---- 6. History survives a reload.
    await app.reload();
    await expect(app.getByTestId("run-block")).toHaveCount(2);
    await expect(app.getByTestId("tool-card")).toHaveCount(2);
    await expect(app.getByTestId("assistant-message").last()).toContainText("The result is 42.");
    await expect(app.getByTestId("assistant-message").first()).toContainText("The page says");

    // ---- 7. Run timeline shows the persisted events, including the approval.
    await app.goto(`http://127.0.0.1:4173/#/runs`);
    await expect(app.getByTestId("run-table").getByRole("row")).toHaveCount(3); // header + 2 runs
    await app.getByTestId("run-table").getByRole("link", { name: /fetch/ }).click();
    const timeline = app.getByTestId("timeline");
    await expect(timeline).toContainText("approval.requested");
    await expect(timeline).toContainText("approval.approved");
    await expect(timeline).toContainText("tool.execution.completed");
    await expect(timeline).toContainText("run.completed");

    // ---- 8. Editing the agent creates version 2, with a visible diff.
    await app.goto(`http://127.0.0.1:4173/#/agents`);
    await app.getByRole("link", { name: "Helper" }).click();
    await app.getByLabel(tr(lang, "agents.instructions")).fill("Always answer in one short sentence.");
    await app.getByTestId("agent-save").click();
    await expect(app.getByTestId("version-list")).toContainText("v2");
    await expect(app.getByTestId("version-diff")).toContainText("instructions");

    // ---- What the database says (the UI is not the source of truth).
    const runs = (await backendOf(bridge).api<{ runs: Array<{ status: string; output: string }> }>("/runs")).data.runs;
    expect(runs.map((r) => r.status)).toEqual(["completed", "completed"]);
    const approvals = (await backendOf(bridge).api<{ approvals: Array<{ status: string }> }>("/approvals?status=approved")).data.approvals;
    expect(approvals).toHaveLength(1);
  });
}
