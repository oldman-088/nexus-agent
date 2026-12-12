import { mkdirSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { ROOT } from "./bridge";
import { expect, openApp, test } from "./fixtures";

const SHOTS = (process.env.NEXUS_E2E_SHOTS ?? join(ROOT, "docs", "screenshots"));
mkdirSync(SHOTS, { recursive: true });

for (const lang of ["ar", "en"] as const) {
  test(`the first-run tour is offered, walks through, stays dismissed and can be reopened (${lang})`, async ({ context, bridge }) => {
    const app = await openApp(context, bridge, { language: lang, route: "/dashboard" });
    await expect(app.getByTestId("tour-invite")).toBeVisible();
    await app.getByTestId("tour-start").click();
    for (let step = 0; step < 4; step += 1) await app.getByTestId("tour-next").click();
    const results = await new AxeBuilder({ page: app }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
    expect(results.violations.map((v) => v.id)).toEqual([]);
    await app.screenshot({ path: join(SHOTS, `p7-tour-${lang}.png`) });
    await app.getByTestId("tour-finish").click();
    await expect(app.getByTestId("tour-invite")).toBeHidden();
    await app.reload();
    await expect(app.getByTestId("tour-again")).toBeVisible();
    await expect(app.getByTestId("tour-invite")).toBeHidden();
    await app.getByTestId("tour-again").click();
    await app.keyboard.press("Escape");
    await expect(app.getByTestId("tour-step")).toHaveCount(0);
  });
}
