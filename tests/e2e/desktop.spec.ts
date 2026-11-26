import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { _electron as electron } from "@playwright/test";
import { ROOT, freePort } from "./bridge";
import { expect, test } from "./fixtures";

// Needs a display (use `xvfb-run` on a headless machine) and a built app: `npm run build`.
test.skip(!process.env.DISPLAY && !process.env.WAYLAND_DISPLAY, "no display available");

test("Electron shell: starts the bridge, serves the UI, hides Node from the page, stops the bridge on quit", async () => {
  const port = await freePort();
  const stateDir = mkdtempSync(join(tmpdir(), "nexus-desktop-"));
  const app = await electron.launch({
    cwd: ROOT,
    // --no-sandbox only because the repo checkout's chrome-sandbox is not setuid-root; packaged builds keep the sandbox.
    args: ["--no-sandbox", "apps/desktop"],
    env: { ...process.env, NEXUS_BRIDGE_PORT: String(port), NEXUS_BRIDGE_STATE_DIR: stateDir },
    timeout: 60_000,
  });
  try {
    const win = await app.firstWindow();
    await expect(win.getByRole("heading", { name: "الاتصالات", level: 1 })).toBeVisible({ timeout: 30_000 });
    expect(win.url()).toMatch(/^app:\/\/nexus\/index\.html#\/connections$/);
    await expect(win.locator("html")).toHaveAttribute("dir", "rtl");

    // The preload hands over the bridge address and token; the page sees no Node APIs.
    const info = await win.evaluate(() => ({
      token: window.nexusDesktop?.bridge?.token?.length ?? 0,
      url: window.nexusDesktop?.bridge?.url,
      require: typeof (window as unknown as { require?: unknown }).require,
      process: typeof (window as unknown as { process?: unknown }).process,
    }));
    expect(info.token).toBeGreaterThanOrEqual(32);
    expect(info.url).toBe(`http://127.0.0.1:${port}`);
    expect(info.require).toBe("undefined");
    expect(info.process).toBe("undefined");

    // No token typing needed: the app is connected to the bridge it supervises.
    await expect(win.locator("header [role=status]")).toContainText("متصل", { timeout: 30_000 });
    await expect(win.getByTestId("start-wizard")).toBeEnabled();

    // The CSP is applied to the UI.
    const csp = await win.evaluate(async () => (await fetch("app://nexus/index.html")).headers.get("content-security-policy"));
    expect(csp).toContain("default-src 'self'");
    expect(csp).toContain("object-src 'none'");

    // External navigation is blocked inside the app window.
    await win.evaluate(() => {
      window.location.href = "https://example.com/";
    });
    await win.waitForTimeout(500);
    expect(win.url()).toMatch(/^app:\/\/nexus\//);

    await win.screenshot({ path: join(ROOT, "docs", "screenshots", "desktop-ar.png") });
  } finally {
    await app.close();
  }
  await expect.poll(async () => fetch(`http://127.0.0.1:${port}/health`).then(() => "up", () => "down"), { timeout: 15_000 }).toBe("down");
  rmSync(stateDir, { recursive: true, force: true });
});
