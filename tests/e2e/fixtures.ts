import { type BrowserContext, test as base, expect, type Page } from "@playwright/test";
import { TestBackend } from "./backend";
import { TestBridge } from "./bridge";

/** The backend that belongs to each test bridge (one pair per test). */
const backends = new WeakMap<TestBridge, TestBackend>();
export const backendOf = (bridge: TestBridge): TestBackend => backends.get(bridge) as TestBackend;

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
  await context.exposeFunction(
    "__nexusTestHttp",
    async (d: { method?: string; url: string; data?: string; headers?: Record<string, string>; timeout?: number }) => {
      try {
        const res = await fetch(d.url, {
          method: d.method ?? "GET",
          body: d.data || undefined,
          headers: d.headers,
          signal: AbortSignal.timeout(d.timeout ?? 60_000),
        });
        return { status: res.status, responseText: await res.text(), timedOut: false };
      } catch (e) {
        return { status: 0, responseText: "", timedOut: (e as Error).name === "TimeoutError" };
      }
    },
  );
  await context.addInitScript(
    ({ code, mock }) => {
      if (location.origin !== mock) return;
      type Res = { status: number; responseText: string; timedOut: boolean };
      const w = window as unknown as Record<string, unknown> & { __nexusTestHttp(d: unknown): Promise<Res> };
      w.GM_getValue = (k: string, d: unknown) => {
        const v = localStorage.getItem(`__gm_test:${k}`);
        return v === null ? d : JSON.parse(v);
      };
      w.GM_setValue = (k: string, v: unknown) => localStorage.setItem(`__gm_test:${k}`, JSON.stringify(v));
      w.GM_deleteValue = (k: string) => localStorage.removeItem(`__gm_test:${k}`);
      w.GM_xmlhttpRequest = (d: {
        url: string;
        onload?: (r: Res) => void;
        onerror?: () => void;
        ontimeout?: () => void;
      }) => {
        const { onload, onerror, ontimeout, ...req } = d;
        w.__nexusTestHttp(req).then(
          (r) => (r.timedOut ? ontimeout?.() : r.status === 0 ? onerror?.() : onload?.(r)),
          () => onerror?.(),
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

/**
 * Opens the NEXUS web app pointed at the test bridge and backend. By default the owner is already signed in
 * (as the desktop app would be after the first run); `signedIn: false` shows the first-run / login screen.
 */
export async function openApp(
  context: BrowserContext,
  bridge: TestBridge,
  opts: { language?: "ar" | "en" | "fa"; theme?: "dark" | "light"; route?: string; signedIn?: boolean; bridgeToken?: boolean } = {},
): Promise<Page> {
  const backend = backendOf(bridge);
  const tokens = opts.signedIn === false ? null : await backend.signIn();
  await context.addInitScript(
    ({ url, token, backendUrl, tokens, language, theme, withToken }) => {
      if (location.port !== "4173") return;
      localStorage.setItem("nexus.bridgeUrl", url);
      localStorage.setItem("nexus.backendUrl", backendUrl);
      localStorage.setItem("nexus.ui-mode", "advanced"); // the existing tests drive every field
      if (withToken) sessionStorage.setItem("nexus.bridgeToken", token);
      localStorage.setItem("nexus.preferences", JSON.stringify({ state: { language, theme }, version: 0 }));
      if (tokens && !sessionStorage.getItem("nexus.access")) {
        sessionStorage.setItem("nexus.access", JSON.stringify({ token: tokens.access_token, exp: Date.now() + tokens.expires_in * 1000 }));
        localStorage.setItem("nexus.refresh", tokens.refresh_token);
      }
    },
    { url: bridge.url, token: bridge.token, backendUrl: backend.url, tokens, language: opts.language ?? "ar", theme: opts.theme ?? "dark", withToken: opts.bridgeToken !== false },
  );
  const app = await context.newPage();
  await app.goto(`${APP}/#${opts.route ?? "/connections"}`);
  if (opts.signedIn !== false && opts.bridgeToken !== false) await expect(app.locator("header [role=status]").first()).toContainText(opts.language === "en" ? "Connected" : "متصل");
  return app;
}

/** A bridge plus its backend, for tests that need custom bridge settings (for example a debugging port). */
export async function startPair(bridgeOpts: Parameters<TestBridge["start"]>[0] = {}): Promise<{ bridge: TestBridge; stop(): Promise<void> }> {
  const bridge = await new TestBridge().start(bridgeOpts);
  const backend = await new TestBackend().start(bridge);
  backends.set(bridge, backend);
  return { bridge, stop: async () => { await backend.stop(); await bridge.stop(); } };
}

export const test = base.extend<{ bridge: TestBridge; backend: TestBackend }>({
  // eslint-disable-next-line no-empty-pattern
  bridge: async ({}, use) => {
    const bridge = await new TestBridge().start();
    const backend = await new TestBackend().start(bridge);
    backends.set(bridge, backend);
    await use(bridge);
    await backend.stop();
    await bridge.stop();
  },
  backend: async ({ bridge }, use) => {
    await use(backendOf(bridge));
  },
});

export { expect };
