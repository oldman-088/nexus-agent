import { request } from "node:http";
import { expect, installUserscript, MOCK, openApp, openPairedProvider, test } from "./fixtures";

type Sent = { request: { request_id: string; status: string }; duplicate: boolean; response: { status: string; content: string; error: { code: string } | null } | null };
const setMode = (mode: string) => (window as unknown as { __mock: { setMode(m: string): void } }).__mock.setMode(mode);

test("the bridge restarts and the paired tab reconnects without pairing again", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const { page } = await openPairedProvider(context, bridge);
  const before = (await bridge.tabs())[0]!.tab_id;

  await bridge.kill();
  expect(await bridge.healthy()).toBe(false);
  await bridge.start({ port: bridge.port, stateDir: bridge.stateDir });

  await expect.poll(async () => (await bridge.tabs()).find((t) => t.connected)?.state, { timeout: 45_000 }).toBe("READY");
  expect((await bridge.tabs())[0]!.tab_id).toBe(before); // same device + tab key -> same tab id
  await expect(page.getByRole("textbox", { name: "Pairing code" })).toHaveCount(0); // no new pairing was asked
  const res = await bridge.api<Sent>("/v1/requests?wait=true", { method: "POST", body: { tab_id: before, text: "after restart", idempotency_key: "restart-key-01" } });
  expect(res.data.response?.status).toBe("completed");
});

test("the web app shows the bridge offline and recovers when it returns", async ({ context, bridge }) => {
  const app = await openApp(context, bridge, { language: "en" });
  await bridge.kill();
  await expect(app.locator("header [role=status]")).toContainText(/Disconnected|Connecting/, { timeout: 20_000 });
  await bridge.start({ port: bridge.port, stateDir: bridge.stateDir });
  await expect(app.locator("header [role=status]")).toContainText("Connected", { timeout: 45_000 });
});

test("reloading the provider page mid-request gives UNCERTAIN_SUBMISSION and never resends", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const { page, tabId } = await openPairedProvider(context, bridge);
  await page.evaluate(setMode, "slow");
  const sent = await bridge.api<Sent>("/v1/requests", { method: "POST", body: { tab_id: tabId, text: "long running", idempotency_key: "reload-key-001" } });
  const id = sent.data.request.request_id;
  await expect(page.locator("[data-role='user']")).toHaveCount(1);
  await expect.poll(async () => (await bridge.api<Sent>(`/v1/requests/${id}`)).data.request.status).toBe("running");

  // A page that kept what it needs carries on reading the answer after a reload. This one lost it.
  await page.evaluate(() => sessionStorage.removeItem("nexus.resume"));
  await page.reload();

  await expect.poll(async () => (await bridge.api<{ request: { status: string; error: { code: string } | null } }>(`/v1/requests/${id}`)).data.request.status, { timeout: 20_000 }).toBe("uncertain");
  const req = (await bridge.api<{ request: { error: { code: string } | null } }>(`/v1/requests/${id}`)).data.request;
  expect(req.error?.code).toBe("UNCERTAIN_SUBMISSION");
  await expect.poll(async () => (await bridge.tabs())[0]?.state, { timeout: 20_000 }).toBe("READY");
  await page.waitForTimeout(1500);
  await expect(page.locator("[data-role='user']")).toHaveCount(0); // the fresh page got nothing: not resent

  // The owner sees it and decides.
  const app = await openApp(context, bridge, { language: "en" });
  const card = app.getByTestId("uncertain-request");
  await expect(card).toContainText(id);
  await card.getByRole("button", { name: "Read the last reply" }).click();
  await expect(card.getByText("No reply found on the page.")).toBeVisible();
});

test("a page reload mid-answer carries on reading it and never sends the prompt again", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const { page, tabId } = await openPairedProvider(context, bridge);
  await page.evaluate(() => sessionStorage.setItem("mock.persist", "1")); // the chat survives a reload, like a real one
  await page.evaluate(setMode, "slow");
  const sent = await bridge.api<Sent>("/v1/requests", { method: "POST", body: { tab_id: tabId, text: "survive me", idempotency_key: "reload-key-002" } });
  const id = sent.data.request.request_id;
  const reply = page.locator("[data-role='assistant']");
  await expect(reply).toContainText("Mock reply", { timeout: 20_000 }); // accepted and being answered
  await expect(reply).not.toContainText("second point");

  await page.reload();

  const read = async () => (await bridge.api<{ request: { status: string }; response?: { content: string } }>(`/v1/requests/${id}`)).data;
  await expect.poll(async () => (await read()).request.status, { timeout: 45_000 }).toBe("completed");
  expect((await read()).response?.content).toContain("second point"); // the whole answer, not the part before the reload
  await expect(page.locator("[data-role='user']")).toHaveCount(1); // one submission
});

test("duplicate idempotency key submits once and returns the same request", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const { page, tabId } = await openPairedProvider(context, bridge);
  const body = { tab_id: tabId, text: "only once", idempotency_key: "dup-key-00001" };
  const a = await bridge.api<Sent>("/v1/requests?wait=true", { method: "POST", body });
  const b = await bridge.api<Sent>("/v1/requests?wait=true", { method: "POST", body });
  expect(a.data.duplicate).toBe(false);
  expect(b.data.duplicate).toBe(true);
  expect(b.data.request.request_id).toBe(a.data.request.request_id);
  expect(b.data.response?.content).toBe(a.data.response?.content);
  await expect(page.locator("[data-role='user']")).toHaveCount(1);
});

test("one request at a time per tab: the second waits in the queue, in order", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const { page, tabId } = await openPairedProvider(context, bridge);
  await page.evaluate(setMode, "slow");
  const first = await bridge.api<Sent>("/v1/requests", { method: "POST", body: { tab_id: tabId, text: "first", idempotency_key: "queue-key-0001" } });
  const second = await bridge.api<Sent>("/v1/requests", { method: "POST", body: { tab_id: tabId, text: "second", idempotency_key: "queue-key-0002" } });
  expect(second.data.request.status).toBe("queued");
  await expect.poll(async () => (await bridge.api<Sent>(`/v1/requests/${first.data.request.request_id}`)).data.request.status).toBe("running");
  expect((await bridge.api<Sent>(`/v1/requests/${second.data.request.request_id}`)).data.request.status).toBe("queued");
  await expect.poll(async () => (await bridge.api<Sent>(`/v1/requests/${second.data.request.request_id}`)).data.request.status, { timeout: 40_000 }).toBe("completed");
  const users = await page.locator("[data-role='user']").allInnerTexts();
  expect(users).toEqual(["first", "second"]);
});

test("unauthorized origins and tokens are refused", async ({ context, bridge }) => {
  const app = await openApp(context, bridge, { language: "en" });

  // A page on an origin that is not enabled cannot open the userscript socket (close code 4403).
  const code = await app.evaluate(
    (url) =>
      new Promise<number>((resolve) => {
        const ws = new WebSocket(`${url.replace("http", "ws")}/v1/userscript`);
        ws.onclose = (e) => resolve(e.code);
        ws.onerror = () => undefined;
      }),
    bridge.url,
  );
  expect(code).toBe(4403);

  // The provider origin cannot open the app event stream either.
  const provider = await context.newPage();
  await provider.goto(`${MOCK}/chat`);
  const code2 = await provider.evaluate(
    (url) =>
      new Promise<number>((resolve) => {
        const ws = new WebSocket(`${url.replace("http", "ws")}/v1/app/events`);
        ws.onclose = (e) => resolve(e.code);
        ws.onerror = () => undefined;
      }),
    bridge.url,
  );
  expect([4403, 1006]).toContain(code2);

  // HTTP API: no token / wrong token -> 401; the userscript endpoint stays open; foreign Host is refused.
  expect((await fetch(`${bridge.url}/v1/tabs`)).status).toBe(401);
  expect((await fetch(`${bridge.url}/v1/tabs`, { headers: { Authorization: "Bearer nope" } })).status).toBe(401);
  expect((await fetch(`${bridge.url}/userscript/nexus.user.js`)).status).toBe(200);
  const foreign = await new Promise<number>((resolve, reject) => {
    // fetch() cannot override Host, so use a raw request.
    const req = request({ host: "127.0.0.1", port: bridge.port, path: "/health", headers: { Host: "evil.example" } }, (res) => {
      res.resume();
      resolve(res.statusCode ?? 0);
    });
    req.on("error", reject);
    req.end();
  });
  expect(foreign).toBe(400);
  await installUserscript(context, bridge);
});

test("revoking a device disconnects its tabs and the script asks to pair again", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const { page } = await openPairedProvider(context, bridge);
  const app = await openApp(context, bridge, { language: "en" });
  app.once("dialog", (d) => void d.accept());
  await app.getByRole("button", { name: "Revoke" }).click();
  await expect(page.getByText("NEXUS access revoked")).toBeVisible({ timeout: 20_000 });
  await expect.poll(async () => (await bridge.tabs()).filter((t) => t.connected).length).toBe(0);
});
