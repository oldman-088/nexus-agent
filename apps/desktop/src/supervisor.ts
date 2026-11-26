import { type ChildProcess, spawn as nodeSpawn } from "node:child_process";
import { EventEmitter } from "node:events";

export type BridgeStatus = "stopped" | "starting" | "running" | "external" | "restarting" | "failed";

export interface SupervisorOptions {
  command: string;
  args: string[];
  cwd?: string;
  env?: NodeJS.ProcessEnv;
  healthUrl: string;
  /** How long to wait for /health after a spawn before treating the start as failed. */
  startTimeoutMs?: number;
  pollMs?: number;
  /** Restart delays grow 1s, 2s, 4s … up to this cap. */
  maxBackoffMs?: number;
  /** After this long healthy, the backoff resets. */
  stableAfterMs?: number;
  spawn?: typeof nodeSpawn;
  fetch?: typeof fetch;
  log?: (msg: string, fields?: Record<string, unknown>) => void;
}

/**
 * Starts the Python bridge, waits for /health, and restarts it with backoff if it exits.
 * If a bridge is already answering on the port (started by hand), it is used as-is ("external").
 * Bridge output is never forwarded: it may only contain ids and lengths, but the shell does not need it.
 */
export class BridgeSupervisor extends EventEmitter {
  private child: ChildProcess | null = null;
  private status: BridgeStatus = "stopped";
  private stopping = false;
  private attempt = 0;
  private timer: NodeJS.Timeout | null = null;
  private healthySince = 0;
  private readonly o: Required<Omit<SupervisorOptions, "cwd" | "env" | "log">> & Pick<SupervisorOptions, "cwd" | "env" | "log">;

  constructor(opts: SupervisorOptions) {
    super();
    this.o = {
      startTimeoutMs: 20_000,
      pollMs: 250,
      maxBackoffMs: 30_000,
      stableAfterMs: 60_000,
      spawn: nodeSpawn,
      fetch: globalThis.fetch,
      ...opts,
    };
  }

  get state(): BridgeStatus {
    return this.status;
  }

  get restarts(): number {
    return this.attempt;
  }

  private set(status: BridgeStatus): void {
    if (status === this.status) return;
    this.status = status;
    this.emit("status", status);
  }

  async healthy(): Promise<boolean> {
    try {
      const resp = await this.o.fetch(this.o.healthUrl, { signal: AbortSignal.timeout(1500) });
      return resp.ok;
    } catch {
      return false;
    }
  }

  /** Resolves once the bridge answers /health (or rejects after the start timeout). */
  async start(): Promise<BridgeStatus> {
    this.stopping = false;
    if (await this.healthy()) {
      this.set("external");
      return this.status;
    }
    this.spawnChild();
    return this.waitHealthy();
  }

  private spawnChild(): void {
    this.set(this.attempt === 0 ? "starting" : "restarting");
    const child = this.o.spawn(this.o.command, this.o.args, { cwd: this.o.cwd, env: this.o.env, stdio: "ignore", windowsHide: true });
    this.child = child;
    this.o.log?.("bridge spawned", { pid: child.pid, attempt: this.attempt });
    child.once("exit", (code, signal) => {
      if (this.child === child) this.child = null;
      this.o.log?.("bridge exited", { code, signal });
      if (this.stopping) {
        this.set("stopped");
        return;
      }
      this.scheduleRestart();
    });
    child.once("error", (err) => {
      this.o.log?.("bridge spawn error", { error: err.message });
    });
  }

  private scheduleRestart(): void {
    if (this.healthySince && Date.now() - this.healthySince > this.o.stableAfterMs) this.attempt = 0;
    this.healthySince = 0;
    const delay = Math.min(this.o.maxBackoffMs, 1000 * 2 ** this.attempt);
    this.attempt += 1;
    this.set("restarting");
    this.emit("restart", { attempt: this.attempt, delayMs: delay });
    this.timer = setTimeout(() => {
      this.timer = null;
      if (this.stopping) return;
      this.spawnChild();
      void this.waitHealthy().catch(() => undefined);
    }, delay);
  }

  private async waitHealthy(): Promise<BridgeStatus> {
    const deadline = Date.now() + this.o.startTimeoutMs;
    while (Date.now() < deadline && !this.stopping) {
      if (await this.healthy()) {
        this.healthySince = Date.now();
        this.set("running");
        return this.status;
      }
      if (!this.child && this.status !== "restarting") break;
      await new Promise((r) => setTimeout(r, this.o.pollMs));
    }
    if (this.stopping) return this.status;
    this.set("failed");
    throw new Error("bridge did not become healthy");
  }

  async stop(): Promise<void> {
    this.stopping = true;
    if (this.timer) clearTimeout(this.timer);
    this.timer = null;
    const child = this.child;
    if (!child || child.exitCode !== null) {
      this.set("stopped");
      return;
    }
    await new Promise<void>((resolve) => {
      const kill = setTimeout(() => child.kill("SIGKILL"), 5000);
      child.once("exit", () => {
        clearTimeout(kill);
        resolve();
      });
      child.kill("SIGTERM");
    });
    this.set("stopped");
  }
}
