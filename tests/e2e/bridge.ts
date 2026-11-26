import { type ChildProcess, spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

export const ROOT = resolve(__dirname, "..", "..");
const PYTHON = existsSync(join(ROOT, ".venv/bin/python")) ? join(ROOT, ".venv/bin/python") : "python3";

export async function freePort(): Promise<number> {
  return new Promise((res) => {
    const s = createServer();
    s.listen(0, "127.0.0.1", () => {
      const addr = s.address();
      const port = typeof addr === "object" && addr ? addr.port : 0;
      s.close(() => res(port));
    });
  });
}

export interface BridgeOptions {
  port?: number;
  stateDir?: string;
  env?: Record<string, string>;
}

/** A real bridge process (python -m nexus_bridge) on a free loopback port with its own state dir. */
export class TestBridge {
  child: ChildProcess | null = null;
  port = 0;
  stateDir = "";
  private env: Record<string, string> = {};

  get url(): string {
    return `http://127.0.0.1:${this.port}`;
  }

  get token(): string {
    return readFileSync(join(this.stateDir, "api-token"), "utf8").trim();
  }

  async start(opts: BridgeOptions = {}): Promise<this> {
    this.port = opts.port ?? this.port ?? (await freePort());
    if (!this.port) this.port = await freePort();
    this.stateDir = opts.stateDir ?? (this.stateDir || mkdtempSync(join(tmpdir(), "nexus-e2e-")));
    this.env = { ...this.env, ...(opts.env ?? {}) };
    this.child = spawn(PYTHON, ["-m", "nexus_bridge"], {
      cwd: ROOT,
      stdio: process.env.NEXUS_E2E_DEBUG ? "inherit" : "ignore",
      env: {
        ...process.env,
        NEXUS_BRIDGE_PORT: String(this.port),
        NEXUS_BRIDGE_STATE_DIR: this.stateDir,
        NEXUS_HEARTBEAT_MS: "2000",
        ...this.env,
      },
    });
    const deadline = Date.now() + 20_000;
    while (Date.now() < deadline) {
      if (await this.healthy()) return this;
      await new Promise((r) => setTimeout(r, 100));
    }
    throw new Error("bridge did not start");
  }

  async healthy(): Promise<boolean> {
    try {
      return (await fetch(`${this.url}/health`)).ok;
    } catch {
      return false;
    }
  }

  /** Hard kill (simulates a crash). */
  async kill(): Promise<void> {
    const child = this.child;
    this.child = null;
    if (!child || child.exitCode !== null) return;
    await new Promise<void>((r) => {
      child.once("exit", () => r());
      child.kill("SIGKILL");
    });
  }

  async stop(cleanup = true): Promise<void> {
    const child = this.child;
    this.child = null;
    if (child && child.exitCode === null) {
      await new Promise<void>((r) => {
        child.once("exit", () => r());
        child.kill("SIGTERM");
      });
    }
    if (cleanup && this.stateDir) rmSync(this.stateDir, { recursive: true, force: true });
  }

  async api<T = Record<string, unknown>>(path: string, init: { method?: string; body?: unknown } = {}): Promise<{ status: number; data: T }> {
    const resp = await fetch(this.url + path, {
      method: init.method ?? "GET",
      headers: { Authorization: `Bearer ${this.token}`, "Content-Type": "application/json" },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
    });
    return { status: resp.status, data: (await resp.json().catch(() => ({}))) as T };
  }

  async tabs(): Promise<Array<Record<string, unknown> & { tab_id: string; state: string; connected: boolean }>> {
    return (await this.api<{ tabs: Array<Record<string, unknown> & { tab_id: string; state: string; connected: boolean }> }>("/v1/tabs")).data.tabs;
  }

  async userscript(): Promise<string> {
    return (await fetch(`${this.url}/userscript/nexus.user.js`)).text();
  }
}
