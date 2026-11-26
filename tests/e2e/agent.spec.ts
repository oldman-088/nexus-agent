import { expect, installUserscript, openPairedProvider, test } from "./fixtures";

type Cmd = { response: { status: string; data: Record<string, unknown> | null; content: string; error: { code: string } | null } };

test("agent mode: repo, submit, keep working, create PR, feedback, new session", async ({ context, bridge }) => {
  await installUserscript(context, bridge);
  const { page, tabId } = await openPairedProvider(context, bridge, "/agent");
  const cmd = async (name: string, args: Record<string, unknown> = {}) =>
    (await bridge.api<Cmd>(`/v1/tabs/${tabId}/commands?wait=true`, { method: "POST", body: { name, args } })).data.response;

  expect((await cmd("select_repo", { repo: "acme/web" })).data).toEqual({ repo: "acme/web" });
  await expect(page.locator("#repo")).toHaveValue("acme/web");

  const first = await cmd("submit", { text: "Add a health endpoint" });
  expect(first.status).toBe("completed");
  await expect.poll(async () => (await bridge.tabs())[0]?.agent_state).toBe("keep_working_visible");

  expect((await cmd("keep_working")).status).toBe("completed");
  await expect.poll(async () => (await bridge.tabs())[0]?.agent_state, { timeout: 20_000 }).toBe("pr_ready");

  const pr = await cmd("create_pr");
  expect(pr.data?.pr_url).toContain("/pr/1");
  expect(String(pr.data?.pr_text)).toContain("acme/web");

  const last = await cmd("read_last_reply");
  expect(String(last.data?.text)).toContain("Mock reply to: continue");

  expect((await cmd("close_feedback")).data).toEqual({ closed: true });
  await expect(page.locator("#feedback")).toBeHidden();
  expect((await cmd("new_session")).status).toBe("completed");
  await expect(page.locator("[data-role='assistant']")).toHaveCount(0);

  // Invalid repo names are refused before they reach the page.
  const bad = await bridge.api(`/v1/tabs/${tabId}/commands`, { method: "POST", body: { name: "select_repo", args: { repo: "../etc" } } });
  expect(bad.status).toBe(422);
});
