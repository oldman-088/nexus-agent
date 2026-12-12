import { type ChildProcess, spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { freePort, ROOT, type TestBridge } from "./bridge";
import { existsSync } from "node:fs";

const PYTHON = existsSync(join(ROOT, ".venv/bin/python")) ? join(ROOT, ".venv/bin/python") : "python3";
export const OWNER = { email: "owner@example.com", password: "correct horse battery", display_name: "Owner", organization_name: "My workspace" };

export interface Tokens {
  access_token: string;
  refresh_token: string;
  expires_in: number;
}

/** A real backend process (python -m app) with its own database, wired to a test bridge. */
export class TestBackend {
  child: ChildProcess | null = null;
  port = 0;
  stateDir = "";
  /** How the process is started; a test may swap the model for a script (still the real backend). */
  args = ["-m", "app"];
  private tokens: Tokens | null = null;

  get url(): string {
    return `http://127.0.0.1:${this.port}`;
  }

  async start(bridge: TestBridge, opts: { port?: number; stateDir?: string } = {}): Promise<this> {
    this.port = opts.port ?? (this.port || (await freePort()));
    this.stateDir = opts.stateDir ?? (this.stateDir || mkdtempSync(join(tmpdir(), "nexus-backend-e2e-")));
    this.child = spawn(PYTHON, this.args, {
      cwd: ROOT,
      stdio: process.env.NEXUS_E2E_DEBUG ? "inherit" : "ignore",
      env: {
        ...process.env,
        NEXUS_BACKEND_PORT: String(this.port),
        NEXUS_BACKEND_STATE_DIR: this.stateDir,
        NEXUS_BRIDGE_URL: bridge.url,
        NEXUS_BRIDGE_STATE_DIR: bridge.stateDir,
        NEXUS_STEP_TIMEOUT_S: "60",
      },
    });
    const deadline = Date.now() + 30_000;
    while (Date.now() < deadline) {
      try {
        if ((await fetch(`${this.url}/api/v1/health`)).ok) return this;
      } catch {
        /* not up yet */
      }
      await new Promise((r) => setTimeout(r, 150));
    }
    throw new Error("backend did not start");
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

  async kill(): Promise<void> {
    const child = this.child;
    this.child = null;
    if (!child || child.exitCode !== null) return;
    await new Promise<void>((r) => {
      child.once("exit", () => r());
      child.kill("SIGKILL");
    });
  }

  /** Creates the owner (first run) or signs in, and returns tokens. */
  async signIn(): Promise<Tokens> {
    if (this.tokens) return this.tokens;
    const status = (await (await fetch(`${this.url}/api/v1/auth/status`)).json()) as { needs_setup: boolean };
    const resp = status.needs_setup
      ? await fetch(`${this.url}/api/v1/auth/setup`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(OWNER) })
      : await fetch(`${this.url}/api/v1/auth/login`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ email: OWNER.email, password: OWNER.password }) });
    this.tokens = (await resp.json()) as Tokens;
    return this.tokens;
  }

  async api<T = Record<string, unknown>>(path: string, init: { method?: string; body?: unknown } = {}): Promise<{ status: number; data: T }> {
    const t = await this.signIn();
    const resp = await fetch(`${this.url}/api/v1${path}`, {
      method: init.method ?? "GET",
      headers: { Authorization: `Bearer ${t.access_token}`, "Content-Type": "application/json" },
      body: init.body === undefined ? undefined : JSON.stringify(init.body),
    });
    return { status: resp.status, data: (await resp.json().catch(() => ({}))) as T };
  }
}
