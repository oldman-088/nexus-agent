import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { _electron as electron } from "@playwright/test";
import { OWNER } from "./backend";
import { ROOT, freePort } from "./bridge";
import { expect, test } from "./fixtures";

// Needs a display (use `xvfb-run` on a headless machine) and a built app: `npm run build`.
test.skip(!process.env.DISPLAY && !process.env.WAYLAND_DISPLAY, "no display available");

test("Electron shell: starts the bridge, serves the UI, hides Node from the page, stops the bridge on quit", async () => {
  const port = await freePort();
  const backendPort = await freePort();
  const stateDir = mkdtempSync(join(tmpdir(), "nexus-desktop-"));
  const backendDir = mkdtempSync(join(tmpdir(), "nexus-desktop-backend-"));
  const app = await electron.launch({
    cwd: ROOT,
    // --no-sandbox only because the repo checkout's chrome-sandbox is not setuid-root; packaged builds keep the sandbox.
    args: ["--no-sandbox", "apps/desktop"],
    env: {
      ...process.env,
      NEXUS_BRIDGE_PORT: String(port),
      NEXUS_BRIDGE_STATE_DIR: stateDir,
      NEXUS_BACKEND_PORT: String(backendPort),
      NEXUS_BACKEND_STATE_DIR: backendDir,
    },
    timeout: 60_000,
  });
  try {
    const win = await app.firstWindow();
    // First run: the supervised backend is reachable, so the app offers to create the owner account.
    await expect(win.getByTestId("setup-form")).toBeVisible({ timeout: 40_000 });
    expect(win.url()).toMatch(/^app:\/\/nexus\/index\.html/);
    await expect(win.locator("html")).toHaveAttribute("dir", "rtl");

    // The preload hands over the bridge address and token; the page sees no Node APIs.
    const info = await win.evaluate(() => ({
      token: window.nexusDesktop?.bridge?.token?.length ?? 0,
      url: window.nexusDesktop?.bridge?.url,
      backend: window.nexusDesktop?.backend?.url,
      require: typeof (window as unknown as { require?: unknown }).require,
      process: typeof (window as unknown as { process?: unknown }).process,
    }));
    expect(info.token).toBeGreaterThanOrEqual(32);
    expect(info.url).toBe(`http://127.0.0.1:${port}`);
    expect(info.require).toBe("undefined");
    expect(info.process).toBe("undefined");

    expect(info.backend).toBe(`http://127.0.0.1:${backendPort}`);
    await win.getByLabel("اسمك").fill(OWNER.display_name);
    await win.getByLabel("البريد الإلكتروني").fill(OWNER.email);
    await win.getByLabel("كلمة المرور", { exact: true }).fill(OWNER.password);
    await win.getByTestId("auth-submit").click();
    // Home is the chat; the command centre is one click away.
    await expect(win.getByTestId("setup-form")).toBeHidden({ timeout: 30_000 });
    await win.goto("app://nexus/index.html#/dashboard");
    await expect(win.getByRole("heading", { name: "مركز القيادة", level: 1 })).toBeVisible({ timeout: 30_000 });

    // No token typing needed: the app is connected to the bridge it supervises.
    await win.goto("app://nexus/index.html#/connections");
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

    await win.screenshot({ path: join(process.env.NEXUS_E2E_SHOTS ?? join(ROOT, "docs", "screenshots"), "desktop-ar.png") });
  } finally {
    await app.close();
  }
  await expect.poll(async () => fetch(`http://127.0.0.1:${port}/health`).then(() => "up", () => "down"), { timeout: 15_000 }).toBe("down");
  await expect.poll(async () => fetch(`http://127.0.0.1:${backendPort}/api/v1/health`).then(() => "up", () => "down"), { timeout: 15_000 }).toBe("down");
  rmSync(backendDir, { recursive: true, force: true });
  rmSync(stateDir, { recursive: true, force: true });
});
