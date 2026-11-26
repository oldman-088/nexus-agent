import { pathToFileURL } from "node:url";
import { app, BrowserWindow, ipcMain, net, protocol, session, shell } from "electron";
import { BACKEND_URL, BRIDGE_URL, pythonCommand, readApiToken, REPO_ROOT, resolveAppFile } from "./paths";
import { BridgeSupervisor } from "./supervisor";

const APP_ORIGIN = "app://nexus";

// Content Security Policy for the UI. Monaco needs inline styles and a blob/self worker.
const CSP = [
  "default-src 'self'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob:",
  "font-src 'self' data:",
  "worker-src 'self' blob:",
  `connect-src 'self' ${BRIDGE_URL} ${BRIDGE_URL.replace("http", "ws")} ${BACKEND_URL} ${BACKEND_URL.replace("http", "ws")}`,
  "object-src 'none'",
  "base-uri 'none'",
  "frame-ancestors 'none'",
].join("; ");

function log(msg: string, fields: Record<string, unknown> = {}): void {
  // ids, states and durations only
  console.info(JSON.stringify({ ts: new Date().toISOString(), src: "desktop", msg, ...fields }));
}

protocol.registerSchemesAsPrivileged([{ scheme: "app", privileges: { standard: true, secure: true, supportFetchAPI: true, codeCache: true } }]);

const supervisor = new BridgeSupervisor({
  command: pythonCommand(),
  args: ["-m", "nexus_bridge"],
  cwd: REPO_ROOT,
  env: { ...process.env, PYTHONUNBUFFERED: "1" },
  healthUrl: `${BRIDGE_URL}/health`,
  log,
});
supervisor.on("status", (status: string) => {
  log("bridge status", { status, restarts: supervisor.restarts });
  for (const win of BrowserWindow.getAllWindows()) win.webContents.send("nexus:bridge-status", status);
});

// The backend (API, workers, event stream). It needs the bridge only for browser connections, so it does not wait for it.
const backend = new BridgeSupervisor({
  command: pythonCommand(),
  args: ["-m", "app"],
  cwd: REPO_ROOT,
  env: { ...process.env, PYTHONUNBUFFERED: "1", NEXUS_BRIDGE_URL: BRIDGE_URL },
  healthUrl: `${BACKEND_URL}/api/v1/health`,
  log,
});
backend.on("status", (status: string) => log("backend status", { status, restarts: backend.restarts }));

ipcMain.on("nexus:bridge-info", (event) => {
  event.returnValue = { url: BRIDGE_URL, token: readApiToken(), status: supervisor.state, backendUrl: BACKEND_URL, backendStatus: backend.state };
});
ipcMain.handle("nexus:bridge-health", async () => ({ status: supervisor.state, healthy: await supervisor.healthy() }));
ipcMain.handle("nexus:backend-health", async () => ({ status: backend.state, healthy: await backend.healthy() }));

function createWindow(): void {
  const win = new BrowserWindow({
    width: 1360,
    height: 880,
    minWidth: 900,
    minHeight: 600,
    title: "NEXUS AGENT OS",
    backgroundColor: "#0e1117",
    webPreferences: {
      preload: `${__dirname}/preload.cjs`,
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webSecurity: true,
      spellcheck: false,
    },
  });
  // Links (Tampermonkey, the userscript, provider sites) open in the owner's normal browser.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//.test(url)) void shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, url) => {
    if (!url.startsWith(`${APP_ORIGIN}/`)) event.preventDefault();
  });
  void win.loadURL(`${APP_ORIGIN}/index.html`);
}

app.whenReady().then(async () => {
  protocol.handle("app", (request) => {
    const url = new URL(request.url);
    const file = url.host === "nexus" ? resolveAppFile(url.pathname) : null;
    if (!file) return new Response("Not found", { status: 404 });
    return net.fetch(pathToFileURL(file).toString());
  });
  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    if (!details.url.startsWith(`${APP_ORIGIN}/`)) return callback({ responseHeaders: details.responseHeaders });
    callback({ responseHeaders: { ...details.responseHeaders, "Content-Security-Policy": [CSP] } });
  });
  session.defaultSession.setPermissionRequestHandler((_wc, _permission, callback) => callback(false));

  const starts = await Promise.allSettled([supervisor.start(), backend.start()]);
  for (const [name, result] of [["bridge", starts[0]], ["backend", starts[1]]] as const) {
    if (result?.status === "rejected") log(`${name} failed to start`, { error: String(result.reason) });
  }
  createWindow();
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

let quitting = false;
app.on("before-quit", (event) => {
  if (quitting) return;
  event.preventDefault();
  quitting = true;
  void Promise.all([supervisor.stop(), backend.stop()]).finally(() => app.quit());
});
app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});
