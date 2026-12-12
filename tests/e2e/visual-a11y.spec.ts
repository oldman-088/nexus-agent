import { mkdirSync } from "node:fs";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import type { Page } from "@playwright/test";
import { chromium } from "@playwright/test";
import { ROOT, TestBridge, freePort } from "./bridge";
import { expect, installUserscript, MOCK, openApp, startPair, test, waitForTab } from "./fixtures";

const SHOTS = (process.env.NEXUS_E2E_SHOTS ?? join(ROOT, "docs", "screenshots"));
mkdirSync(SHOTS, { recursive: true });

type Lang = "ar" | "en" | "fa";
const CASES: Array<{ language: Lang; theme: "dark" | "light" }> = [
  { language: "ar", theme: "dark" },
  { language: "en", theme: "dark" },
  { language: "ar", theme: "light" },
  { language: "fa", theme: "dark" },
];

async function axe(page: Page, label: string): Promise<void> {
  const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const summary = results.violations.map((v) => `${v.id} (${v.impact}): ${v.nodes.map((n) => n.target.join(" ")).slice(0, 3).join(" | ")}`);
  expect(summary, `axe violations on ${label}`).toEqual([]);
}

async function pairProvider(context: import("@playwright/test").BrowserContext, bridge: TestBridge): Promise<void> {
  await installUserscript(context, bridge);
  const provider = await context.newPage();
  await provider.goto(`${MOCK}/chat`);
  const input = provider.getByRole("textbox", { name: "Pairing code" });
  const { data } = await bridge.api<{ code: string }>("/v1/pairing/code", { method: "POST" });
  await input.fill(data.code);
  await input.press("Enter");
  await waitForTab(bridge);
}

for (const { language, theme } of CASES) {
  test(`Connection Manager (${language}, ${theme}): direction, screenshot, accessibility`, async ({ context, bridge }) => {
    await pairProvider(context, bridge);
    const app = await openApp(context, bridge, { language, theme });
    await expect(app.getByTestId("tab-row")).toBeVisible();
    const dir = language === "en" ? "ltr" : "rtl";
    await expect(app.locator("html")).toHaveAttribute("dir", dir);
    await expect(app.locator("html")).toHaveAttribute("lang", language);
    await expect(app.locator("html")).toHaveAttribute("data-theme", theme);

    // Mirrored layout: the sidebar is at the start edge (right in RTL, left in LTR).
    const aside = (await app.locator("aside").boundingBox())!;
    const main = (await app.locator("main").boundingBox())!;
    if (dir === "rtl") expect(aside.x).toBeGreaterThan(main.x);
    else expect(aside.x).toBeLessThan(main.x);

    // URLs and ids stay left-to-right inside RTL text.
    await expect(app.getByTestId("tab-row").locator("bdi[dir=ltr]").first()).toBeVisible();

    await axe(app, `connections ${language}/${theme}`);
    await app.screenshot({ path: join(SHOTS, `connections-${language}-${theme}.png`), fullPage: true });
  });
}

test("wizard and live panel: accessible in Arabic (RTL) and English (LTR)", async () => {
  const cdpPort = await freePort();
  const browser = await chromium.launch({ args: [`--remote-debugging-port=${cdpPort}`] });
  const pair = await startPair({ env: { NEXUS_CDP_URL: `http://127.0.0.1:${cdpPort}` } });
  const bridge = pair.bridge;
  try {
    for (const language of ["ar", "en"] as const) {
      const context = await browser.newContext({ viewport: { width: 1360, height: 1000 } });
      await pairProvider(context, bridge).catch(() => undefined);
      const app = await openApp(context, bridge, { language });

      // Wizard dialog.
      await app.getByTestId("start-wizard").click();
      await expect(app.getByTestId("wizard")).toBeVisible();
      await axe(app, `wizard ${language}`);
      await app.screenshot({ path: join(SHOTS, `wizard-${language}.png`) });
      await app.keyboard.press("Escape");
      await expect(app.getByTestId("wizard")).toBeHidden();

      // Live browser panel (managed browser attached).
      const tabs = await bridge.tabs();
      if (tabs[0]) {
        await app.getByTestId("tab-row").first().getByRole("button", { name: language === "ar" ? "عرض مباشر" : "Live view" }).click();
        await expect(app.getByTestId("live-screen").locator("img")).toHaveAttribute("src", /^data:image/, { timeout: 20_000 });
        await axe(app, `live ${language}`);
        await app.screenshot({ path: join(SHOTS, `live-browser-${language}.png`) });
      }
      await context.close();
      const reset = await bridge.api("/v1/devices");
      for (const d of (reset.data as { devices: Array<{ device_id: string }> }).devices) {
        await bridge.api(`/v1/devices/${d.device_id}/revoke`, { method: "POST" });
      }
    }
  } finally {
    await pair.stop();
    await browser.close();
  }
});

test("keyboard: skip link, command palette (Ctrl+K), Escape closes dialogs", async ({ context, bridge }) => {
  const app = await openApp(context, bridge, { language: "en" });
  await app.keyboard.press("Tab");
  await expect(app.getByRole("link", { name: "Skip to content" })).toBeFocused();

  await app.keyboard.press("Control+k");
  const palette = app.getByRole("dialog", { name: "Command palette" });
  await expect(palette).toBeVisible();
  await app.keyboard.type("settings");
  await app.keyboard.press("Enter");
  await expect(app).toHaveURL(/#\/settings$/);
  await expect(app.getByRole("heading", { name: "Settings", level: 1 })).toBeVisible();

  await app.keyboard.press("Control+k");
  await app.keyboard.type("theme");
  await app.keyboard.press("Enter");
  await expect(app.locator("html")).toHaveAttribute("data-theme", "light");
  await axe(app, "settings light");

  await app.keyboard.press("Control+k");
  await expect(palette).toBeVisible();
  await app.keyboard.press("Escape");
  await expect(palette).toBeHidden();
});

test("without a bridge token the app explains how to get one (signed in)", async ({ context, bridge }) => {
  const app = await openApp(context, bridge, { language: "en", bridgeToken: false });
  await expect(app.getByText("Connect this page to the local bridge")).toBeVisible();
  await expect(app.getByTestId("start-wizard")).toBeDisabled();
  await expect(app.getByRole("button", { name: "Set up" })).toBeDisabled(); // local model card: not available yet
  await axe(app, "token gate");
});

test("first-run and login screens are accessible in Arabic and English", async ({ context, bridge }) => {
  for (const language of ["ar", "en"] as const) {
    const app = await openApp(context, bridge, { language, route: "/", signedIn: false });
    await expect(app.getByTestId("setup-form")).toBeVisible();
    await axe(app, `setup ${language}`);
    await app.screenshot({ path: join(SHOTS, `setup-${language}.png`) });
    await app.close();
  }
});
