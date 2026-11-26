import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join, normalize, resolve, sep } from "node:path";

export const REPO_ROOT = resolve(__dirname, "..", "..", "..");
export const WEB_DIST = process.env.NEXUS_WEB_DIST ?? join(REPO_ROOT, "apps", "web", "dist");
export const BRIDGE_PORT = Number(process.env.NEXUS_BRIDGE_PORT ?? 4317);
export const BRIDGE_URL = `http://127.0.0.1:${BRIDGE_PORT}`;
export const BACKEND_PORT = Number(process.env.NEXUS_BACKEND_PORT ?? 4318);
export const BACKEND_URL = `http://127.0.0.1:${BACKEND_PORT}`;
export const STATE_DIR = process.env.NEXUS_BRIDGE_STATE_DIR ?? join(homedir(), ".nexus", "bridge");

export function pythonCommand(): string {
  if (process.env.NEXUS_PYTHON) return process.env.NEXUS_PYTHON;
  const venv = process.platform === "win32" ? join(REPO_ROOT, ".venv", "Scripts", "python.exe") : join(REPO_ROOT, ".venv", "bin", "python");
  return existsSync(venv) ? venv : "python3";
}

export function readApiToken(): string | null {
  try {
    const token = readFileSync(join(STATE_DIR, "api-token"), "utf8").trim();
    return token.length >= 32 ? token : null;
  } catch {
    return null;
  }
}

/** Maps an app://nexus/<path> request to a file inside the web build, refusing anything outside it. */
export function resolveAppFile(urlPath: string, root = WEB_DIST): string | null {
  let rel: string;
  try {
    rel = decodeURIComponent(urlPath.split("?")[0] ?? "/");
  } catch {
    return null;
  }
  if (rel === "/" || rel === "") rel = "/index.html";
  const full = normalize(join(root, rel));
  const base = normalize(root.endsWith(sep) ? root : root + sep);
  return full.startsWith(base) ? full : null;
}
