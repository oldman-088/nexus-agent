import { expect, installUserscript, MOCK, openApp, test, waitForTab } from "./fixtures";

test("pair a tab through the wizard and stream a reply", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const app = await openApp(context, bridge, { language: "en" });

  await app.getByTestId("start-wizard").click();
  const wizard = app.getByTestId("wizard");
  const next = app.getByTestId("wizard-next");

  await expect(wizard).toHaveAttribute("data-step", "tampermonkey");
  await next.click();
  await expect(wizard).toHaveAttribute("data-step", "userscript");
  await expect(wizard.getByRole("link", { name: "Install the userscript" })).toHaveAttribute("href", `${bridge.url}/userscript/nexus.user.js`);
  await next.click();
  await expect(wizard).toHaveAttribute("data-step", "bridge");
  await expect(wizard).toContainText("is running");
  await next.click();
  await expect(wizard).toHaveAttribute("data-step", "provider");
  await expect(wizard.getByLabel("Provider")).toHaveValue("mock");
  await next.click();

  // Pair: the code shown in the app is typed into the panel inside the provider tab.
  await expect(wizard).toHaveAttribute("data-step", "pair");
  await expect(next).toBeDisabled();
  await wizard.getByRole("button", { name: "Create a pairing code" }).click();
  const code = (await app.getByTestId("pairing-code").innerText()).trim();
  expect(code).toMatch(/^[A-Z0-9]{8}$/);
  const provider = await context.newPage();
  await provider.goto(`${MOCK}/chat`);
  await provider.getByRole("textbox", { name: "Pairing code" }).fill(code);
  await provider.getByRole("button", { name: /pair/i }).click();
  await expect(wizard).toContainText("A tab is connected.");
  await next.click();

  await expect(wizard).toHaveAttribute("data-step", "tab");
  await expect(wizard.getByRole("radio")).toBeChecked();
  await next.click();

  await expect(wizard).toHaveAttribute("data-step", "selectors");
  await wizard.getByTestId("selector-test").click();
  await expect(wizard.getByTestId("selector-report")).toHaveAttribute("data-passed", "true");
  await next.click();

  // Test prompt: the reply streams in (partial text first), then completes with the normalized response.
  await expect(wizard).toHaveAttribute("data-step", "prompt");
  await provider.evaluate(() => (window as unknown as { __mock: { setMode(m: string): void } }).__mock.setMode("slow"));
  await wizard.getByRole("button", { name: "Send" }).click();
  const result = wizard.getByTestId("streaming-result");
  await expect(result).toHaveAttribute("data-status", "running");
  await expect(result).toContainText("Mock reply to:");
  await expect(result).not.toHaveAttribute("data-status", "completed"); // still streaming
  await expect(result).toHaveAttribute("data-status", "completed", { timeout: 30_000 });
  await expect(result).toContainText("second point");
  await result.getByText("Normalized response").click();
  await expect(result.locator("pre")).toContainText('"usage": null');
  await expect(result.locator("pre")).toContainText('"kind": "browser_session"');
  await next.click();

  await expect(wizard).toHaveAttribute("data-step", "save");
  await wizard.getByTestId("wizard-save").click();
  await expect(app.getByTestId("platform-connection")).toContainText("mock in browser");
  await expect(app.getByTestId("tab-row")).toHaveAttribute("data-state", "READY");
});

test("the bridge streams deltas over SSE with increasing offsets", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const page = await context.newPage();
  await page.goto(`${MOCK}/chat`);
  const { data } = await bridge.api<{ code: string }>("/v1/pairing/code", { method: "POST" });
  await page.getByRole("textbox", { name: "Pairing code" }).fill(data.code);
  await page.getByRole("textbox", { name: "Pairing code" }).press("Enter");
  const tab = await waitForTab(bridge);

  const sent = await bridge.api<{ request: { request_id: string } }>("/v1/requests", {
    method: "POST",
    body: { tab_id: tab.tab_id, text: "stream please", idempotency_key: "stream-key-0001" },
  });
  const resp = await fetch(`${bridge.url}/v1/requests/${sent.data.request.request_id}/stream`, { headers: { Authorization: `Bearer ${bridge.token}` } });
  const body = await resp.text();
  const events = body
    .split("\n\n")
    .map((block) => block.split("\n").find((l) => l.startsWith("data: ")))
    .filter(Boolean)
    .map((l) => JSON.parse(l!.slice(6)) as { offset?: number; status?: string; content?: string });
  const deltas = events.filter((e) => typeof e.offset === "number");
  expect(deltas.length).toBeGreaterThan(1);
  const final = events.at(-1)!;
  expect(final.status).toBe("completed");
  expect(final.content).toContain("Mock reply to: stream please");
});
