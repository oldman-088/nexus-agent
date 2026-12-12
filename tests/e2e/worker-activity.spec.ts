import { readFileSync } from "node:fs";
import { join } from "node:path";
import { backendOf, expect, openApp, test } from "./fixtures";
import { ROOT } from "./bridge";
import { finish, seedTeam } from "./team";

const APPURL = "http://127.0.0.1:4173/#";
const tr = (lang: string, key: string): string =>
  key.split(".").reduce<unknown>((o, k) => (o as Record<string, unknown>)[k], JSON.parse(readFileSync(join(ROOT, "apps/web/src/i18n/locales", `${lang}.json`), "utf8")) as unknown) as string;

for (const lang of ["ar", "en", "fa"] as const) {
  test(`what a worker did and how its work was reviewed (${lang})`, async ({ context, bridge }, info) => {
    test.setTimeout(180_000);
    const backend = backendOf(bridge);
    await backend.stop(false);
    backend.args = [join(ROOT, "tests/e2e/scripted_backend.py")];
    await backend.start(bridge);
    const app = await openApp(context, bridge, { language: lang, route: "/teams" });
    const { teamId } = await seedTeam(backend, 5);

    const mission = (
      await backend.api<{ id: string }>("/missions", { method: "POST", body: { team_id: teamId, title: "Greeter", objective: "Build a greeting module [request-changes]", auto_approve_plan: true, limits: { worker_steps: 8 } } })
    ).data;
    expect(await finish(backend, mission.id)).toBe("completed");

    await app.goto(`${APPURL}/missions/${mission.id}?tab=tasks`);
    await app.locator(".react-flow__node").first().click();
    const drawer = app.getByTestId("task-drawer");
    const activity = drawer.getByTestId("task-activity");
    await expect(activity.getByTestId("work-step").first()).toBeVisible();
    await expect(activity).toContainText(tr(lang, "work.tool.list"));
    await expect(activity).toContainText(tr(lang, "work.denied"));
    await expect(activity.locator('[data-outcome="not_run"]').first()).toContainText(tr(lang, "work.outcome.not_run"));
    const cycles = drawer.getByTestId("task-cycles");
    await expect(cycles).toContainText(tr(lang, "work.cycles.title"));
    await expect(cycles.locator('[data-verdict="request_changes"]').first()).toBeVisible();
    await expect(cycles.locator('[data-verdict="approve"]').first()).toBeVisible();
    await expect(app.locator("html")).toHaveAttribute("dir", lang === "en" ? "ltr" : "rtl");
    // nothing sticks out of the dialog sideways
    expect(await drawer.evaluate((el) => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
    await info.attach(`drawer-${lang}`, { body: await app.screenshot(), contentType: "image/png" });
    if (process.env.NEXUS_SHOTS) {
      await app.screenshot({ path: join(process.env.NEXUS_SHOTS, `activity-${lang}.png`) });
      await cycles.scrollIntoViewIfNeeded();
      await app.screenshot({ path: join(process.env.NEXUS_SHOTS, `cycles-${lang}.png`) });
    }
  });
}
