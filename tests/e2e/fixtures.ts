import { type BrowserContext, test as base, expect, type Page } from "@playwright/test";
import { TestBridge } from "./bridge";

export const MOCK = "http://127.0.0.1:4500";
export const APP = "http://127.0.0.1:4173";

/**
 * Injects the userscript served by the bridge into every mock-provider page of the context, together with
 * stand-ins for the Tampermonkey APIs it uses. In the real extension GM_* storage is private to the userscript;
 * here it is backed by the page's localStorage under a test-only prefix so that a reload keeps the paired
 * credential (as Tampermonkey would). GM_xmlhttpRequest goes through Node, which, like Tampermonkey, is not
 * subject to the page's CORS rules.
 */
export async function installUserscript(context: BrowserContext, bridge: TestBridge): Promise<void> {
  const script = await bridge.userscript();
  await context.exposeFunction("__nexusTestHttp", async (url: string) => {
    try {
      return (await fetch(url)).ok;
    } catch {
      return false;
    }
  });
  await context.addInitScript(
    ({ code, mock }) => {
      if (location.origin !== mock) return;
      const w = window as unknown as Record<string, unknown> & { __nexusTestHttp(url: string): Promise<boolean> };
      w.GM_getValue = (k: string, d: unknown) => {
        const v = localStorage.getItem(`__gm_test:${k}`);
        return v === null ? d : JSON.parse(v);
      };
      w.GM_setValue = (k: string, v: unknown) => localStorage.setItem(`__gm_test:${k}`, JSON.stringify(v));
      w.GM_deleteValue = (k: string) => localStorage.removeItem(`__gm_test:${k}`);
      w.GM_xmlhttpRequest = (d: { url: string; onload?: () => void; onerror?: () => void }) => {
        w.__nexusTestHttp(d.url).then(
          (ok) => (ok ? d.onload?.() : d.onerror?.()),
          () => d.onerror?.(),
        );
      };
      const run = (): void => {
        const s = document.createElement("script");
        s.textContent = code;
        document.documentElement.appendChild(s);
        s.remove();
      };
      if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run, { once: true });
      else run();
    },
    { code: script, mock: MOCK },
  );
}

export async function waitForTab(bridge: TestBridge, predicate: (t: { state: string; connected: boolean; page_url?: unknown }) => boolean = (t) => t.state === "READY") {
  let found: Awaited<ReturnType<TestBridge["tabs"]>>[number] | undefined;
  await expect
    .poll(
      async () => {
        found = (await bridge.tabs()).find(predicate);
        return Boolean(found);
      },
      { timeout: 20_000 },
    )
    .toBe(true);
  return found!;
}

/** Opens the mock provider with the userscript and pairs it through the in-page panel. */
export async function openPairedProvider(context: BrowserContext, bridge: TestBridge, path = "/chat"): Promise<{ page: Page; tabId: string }> {
  const page = await context.newPage();
  await page.goto(MOCK + path);
  const codeInput = page.getByRole("textbox", { name: "Pairing code" });
  await expect(codeInput).toBeVisible();
  const { data } = await bridge.api<{ code: string }>("/v1/pairing/code", { method: "POST" });
  await codeInput.fill(data.code);
  await codeInput.press("Enter");
  const tab = await waitForTab(bridge, (t) => t.state === "READY" && String(t.page_url).includes(path));
  return { page, tabId: tab.tab_id as string };
}

/** Opens the NEXUS web app pointed at the test bridge, with its token (as the desktop preload would). */
export async function openApp(context: BrowserContext, bridge: TestBridge, opts: { language?: "ar" | "en" | "fa"; theme?: "dark" | "light"; route?: string } = {}): Promise<Page> {
  await context.addInitScript(
    ({ url, token, language, theme }) => {
      if (location.port !== "4173") return;
      localStorage.setItem("nexus.bridgeUrl", url);
      sessionStorage.setItem("nexus.bridgeToken", token);
      localStorage.setItem("nexus.preferences", JSON.stringify({ state: { language, theme }, version: 0 }));
    },
    { url: bridge.url, token: bridge.token, language: opts.language ?? "ar", theme: opts.theme ?? "dark" },
  );
  const app = await context.newPage();
  await app.goto(`${APP}/#${opts.route ?? "/connections"}`);
  await expect(app.locator("header [role=status]")).toContainText(opts.language === "en" ? "Connected" : opts.language === "fa" ? "متصل" : "متصل");
  return app;
}

export const test = base.extend<{ bridge: TestBridge }>({
  // eslint-disable-next-line no-empty-pattern
  bridge: async ({}, use) => {
    const bridge = await new TestBridge().start();
    await use(bridge);
    await bridge.stop();
  },
});

export { expect };
