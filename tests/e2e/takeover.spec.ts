import { chromium } from "@playwright/test";
import { freePort } from "./bridge";
import { APP, expect, installUserscript, MOCK, openApp, startPair, test, waitForTab } from "./fixtures";

const setMode = (mode: string) => (window as unknown as { __mock: { setMode(m: string): void } }).__mock.setMode(mode);

// A human check appears: NEXUS stops, the Live Browser panel opens by itself, the owner solves the check
// through the live picture, then presses Resume and the same request completes.
test("verification: auto-open live view, owner takes over, Resume", async () => {
  const cdpPort = await freePort();
  const browser = await chromium.launch({ args: [`--remote-debugging-port=${cdpPort}`] });
  const pair = await startPair({ env: { NEXUS_CDP_URL: `http://127.0.0.1:${cdpPort}` } });
  const bridge = pair.bridge;
  try {
    const context = await browser.newContext({ viewport: { width: 1200, height: 800 } });
    await installUserscript(context, bridge);

    const provider = await context.newPage();
    await provider.goto(`${MOCK}/chat`);
    const input = provider.getByRole("textbox", { name: "Pairing code" });
    const { data } = await bridge.api<{ code: string }>("/v1/pairing/code", { method: "POST" });
    await input.fill(data.code);
    await input.press("Enter");
    const tab = await waitForTab(bridge);
    await provider.evaluate(setMode, "verification");

    const app = await openApp(context, bridge, { language: "en" });
    await app.setViewportSize({ width: 1400, height: 1300 }); // tall enough that the live picture never scrolls
    const sent = await bridge.api<{ request: { request_id: string } }>("/v1/requests", {
      method: "POST",
      body: { tab_id: tab.tab_id, text: "needs a human check", idempotency_key: "verify-key-001" },
    });
    const requestId = sent.data.request.request_id;

    // 1. NEXUS stops and waits (it does not click the check).
    await expect.poll(async () => (await bridge.tabs())[0]?.state, { timeout: 20_000 }).toBe("WAITING_FOR_USER");
    await expect(provider.locator("#human-check")).toBeVisible();

    // 2. The panel opens automatically with the banner and a live picture.
    const banner = app.getByRole("alert").filter({ hasText: "This agent needs you" });
    await expect(banner).toBeVisible();
    await expect(app.getByText("Live", { exact: true })).toBeVisible({ timeout: 20_000 });
    const screen = app.getByTestId("live-screen").locator("img");
    await expect(screen).toHaveAttribute("src", /^data:image\/jpeg;base64,/);

    // While waiting, only read-only commands run; a normal prompt must not be dispatched.
    const last = await bridge.api<{ response: { status: string } }>(`/v1/tabs/${tab.tab_id}/commands?wait=true`, {
      method: "POST",
      body: { name: "read_last_reply", args: {} },
    });
    expect(last.data.response.status).toBe("completed");

    // 3. The owner clicks the check's button *through the live picture*.
    const box = (await provider.locator("#human-check-confirm").boundingBox())!;
    const view = provider.viewportSize()!;
    const img = (await screen.boundingBox())!;
    await screen.click({ position: { x: ((box.x + box.width / 2) / view.width) * img.width, y: ((box.y + box.height / 2) / view.height) * img.height } });
    await expect(provider.locator("#human-check")).toBeHidden({ timeout: 10_000 });

    // Still stopped until the owner decides to continue.
    expect((await bridge.tabs())[0]?.state).toBe("WAITING_FOR_USER");

    // 4. Resume: the same request finishes.
    await banner.getByRole("button", { name: "Resume" }).click();
    await expect
      .poll(async () => (await bridge.api<{ request: { status: string } }>(`/v1/requests/${requestId}`)).data.request.status, { timeout: 30_000 })
      .toBe("completed");
    const done = await bridge.api<{ response: { content: string } }>(`/v1/requests/${requestId}`);
    expect(done.data.response.content).toContain("Mock reply to: needs a human check");
    await expect(banner).toBeHidden();
    await expect(provider.locator("[data-role='user']")).toHaveCount(1); // submitted once
  } finally {
    await pair.stop();
    await browser.close();
  }
});

test("without a managed browser the live view says so and the real tab can still be focused", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const provider = await context.newPage();
  await provider.goto(`${MOCK}/chat`);
  const input = provider.getByRole("textbox", { name: "Pairing code" });
  const { data } = await bridge.api<{ code: string }>("/v1/pairing/code", { method: "POST" });
  await input.fill(data.code);
  await input.press("Enter");
  await waitForTab(bridge);
  const app = await openApp(context, bridge, { language: "en" });
  await app.getByTestId("tab-row").getByRole("button", { name: "Live view" }).click();
  await expect(app.getByText("The live picture is not available")).toBeVisible();
  await app.getByRole("button", { name: "Focus the real tab" }).click();
  await expect(app.getByText("The tab's title is flashing")).toBeVisible();
  await expect.poll(() => provider.title(), { timeout: 5000 }).toContain("NEXUS");
  expect(APP).toContain("4173");
});
