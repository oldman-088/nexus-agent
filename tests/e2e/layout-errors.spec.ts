import { expect, installUserscript, openApp, openPairedProvider, test } from "./fixtures";

type Sent = { request: { request_id: string; status: string }; response: { status: string; content: string; error: { code: string } | null } | null };

const setMode = (mode: string) => (window as unknown as { __mock: { setMode(m: string): void } }).__mock.setMode(mode);

test("a changed page layout is fixed by editing the adapter YAML in the app", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const { page, tabId } = await openPairedProvider(context, bridge);
  await page.evaluate(setMode, "layout_change");

  // The composer moved: the request fails with a clear error instead of typing somewhere else.
  const failed = await bridge.api<Sent>("/v1/requests?wait=true", { method: "POST", body: { tab_id: tabId, text: "hello", idempotency_key: "layout-key-01" } });
  expect(failed.data.response?.status).toBe("failed");
  expect(failed.data.response?.error?.code).toBe("SELECTOR_NOT_FOUND");

  const app = await openApp(context, bridge, { language: "en" });
  await app.getByTestId("edit-adapter-mock").click();
  const editor = app.getByTestId("adapter-editor");
  await expect(editor.locator(".monaco-editor")).toBeVisible({ timeout: 30_000 });

  // The live selector test shows the missing elements.
  await app.getByTestId("selector-test").click();
  await expect(app.getByTestId("selector-report")).toHaveAttribute("data-passed", "false");

  // Edit the YAML with Monaco's find/replace, as an owner would.
  await editor.locator(".monaco-editor .view-lines").click();
  const replaceAll = async (from: string, to: string) => {
    await app.keyboard.press("Control+H");
    const widget = app.locator(".find-widget");
    await expect(widget).toBeVisible();
    await widget.locator('textarea[aria-label="Find"]').fill(from);
    await widget.locator('textarea[aria-label="Replace"]').fill(to);
    await app.keyboard.press("Control+Alt+Enter");
    await app.keyboard.press("Escape");
  };
  await replaceAll('"#composer"', '"#composer-v2"');
  await replaceAll('"#send"', '"#send-v2"');
  await app.getByTestId("adapter-save").click();
  await expect(app.getByText(/Saved\. Sent to 1 tab/)).toBeVisible();

  await app.getByTestId("selector-test").click();
  await expect(app.getByTestId("selector-report")).toHaveAttribute("data-passed", "true");

  // The same prompt now works, with no code change and no reload of the provider tab.
  const ok = await bridge.api<Sent>("/v1/requests?wait=true", { method: "POST", body: { tab_id: tabId, text: "hello again", idempotency_key: "layout-key-02" } });
  expect(ok.data.response?.status).toBe("completed");
  expect(ok.data.response?.content).toContain("Mock reply to: hello again");

  // The override is visible and can be reset.
  await expect(app.getByText("Edited")).toBeVisible();
});

test("session expired: the request fails, the tab waits for the owner", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const { page, tabId } = await openPairedProvider(context, bridge);
  await page.evaluate(setMode, "session_expired");
  const res = await bridge.api<Sent>("/v1/requests?wait=true", { method: "POST", body: { tab_id: tabId, text: "hi", idempotency_key: "expired-key-01" } });
  expect(res.data.response?.status).toBe("failed");
  expect(res.data.response?.error?.code).toBe("SESSION_EXPIRED");
  await expect.poll(async () => (await bridge.tabs())[0]?.state).toBe("SESSION_EXPIRED");

  // Nothing else is sent while blocked: a new prompt waits in the queue.
  const queued = await bridge.api<Sent>("/v1/requests", { method: "POST", body: { tab_id: tabId, text: "later", idempotency_key: "expired-key-02" } });
  expect(queued.data.request.status).toBe("queued");
  await page.waitForTimeout(1500);
  expect((await bridge.api<{ request: { status: string } }>(`/v1/requests/${queued.data.request.request_id}`)).data.request.status).toBe("queued");

  // The owner signs in again (here: the banner goes away) and presses Resume.
  await page.evaluate(() => {
    document.getElementById("session-expired")?.remove();
  });
  await page.evaluate(setMode, "none");
  const app = await openApp(context, bridge, { language: "en" });
  await expect(app.getByTestId("tab-row")).toHaveAttribute("data-state", "SESSION_EXPIRED");
  await app.getByTestId("tab-row").getByRole("button", { name: "Resume" }).click();
  await expect.poll(async () => (await bridge.api<{ request: { status: string } }>(`/v1/requests/${queued.data.request.request_id}`)).data.request.status, { timeout: 20_000 }).toBe("completed");
});

test("rate limited: the tab stops and waits, nothing is retried automatically", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const { page, tabId } = await openPairedProvider(context, bridge);
  await page.evaluate(setMode, "rate_limited");
  const res = await bridge.api<Sent>("/v1/requests?wait=true", { method: "POST", body: { tab_id: tabId, text: "hi", idempotency_key: "rate-key-0001" } });
  expect(res.data.response?.error?.code).toBe("RATE_LIMITED");
  await expect.poll(async () => (await bridge.tabs())[0]?.state).toBe("RATE_LIMITED");
  await page.waitForTimeout(2000);
  // Exactly one user message reached the page: no automatic retry.
  await expect(page.locator("[data-role='user']")).toHaveCount(1);
});
