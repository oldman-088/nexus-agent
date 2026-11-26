import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { resolveAppFile } from "../src/paths";
import { type BridgeStatus, BridgeSupervisor } from "../src/supervisor";

const FAKE = join(__dirname, "fake-bridge.mjs");

async function freePort(): Promise<number> {
  return new Promise((resolve) => {
    const s = createServer();
    s.listen(0, "127.0.0.1", () => {
      const { port } = s.address() as AddressInfo;
      s.close(() => resolve(port));
    });
  });
}

let sup: BridgeSupervisor | null = null;
afterEach(async () => {
  await sup?.stop();
  sup = null;
});

function make(port: number, env: Record<string, string> = {}): BridgeSupervisor {
  return new BridgeSupervisor({
    command: process.execPath,
    args: [FAKE],
    env: { ...process.env, FAKE_PORT: String(port), ...env },
    healthUrl: `http://127.0.0.1:${port}/health`,
    startTimeoutMs: 8000,
    pollMs: 50,
    maxBackoffMs: 200,
  });
}

describe("BridgeSupervisor", () => {
  it("starts the bridge and waits for /health", async () => {
    const port = await freePort();
    sup = make(port);
    expect(await sup.start()).toBe("running");
    expect(await sup.healthy()).toBe(true);
    await sup.stop();
    expect(sup.state).toBe("stopped");
    expect(await sup.healthy()).toBe(false);
  });

  it("restarts the bridge after it crashes", async () => {
    const port = await freePort();
    sup = make(port, { CRASH_AFTER_MS: "300" });
    const seen: BridgeStatus[] = [];
    sup.on("status", (s: BridgeStatus) => seen.push(s));
    await sup.start();
    await new Promise<void>((resolve) => {
      sup?.on("status", (s: BridgeStatus) => {
        if (s === "running" && seen.includes("restarting")) resolve();
      });
    });
    expect(seen).toContain("restarting");
    expect(sup.restarts).toBeGreaterThanOrEqual(1);
  }, 15_000);

  it("uses a bridge that is already running instead of spawning another", async () => {
    const port = await freePort();
    const server = createServer((_q, r) => r.end("ok")).listen(port, "127.0.0.1");
    try {
      sup = make(port);
      expect(await sup.start()).toBe("external");
    } finally {
      server.close();
    }
  });

  it("reports failure when the bridge never becomes healthy", async () => {
    const port = await freePort();
    sup = new BridgeSupervisor({
      command: process.execPath,
      args: ["-e", "setTimeout(() => {}, 10000)"],
      healthUrl: `http://127.0.0.1:${port}/health`,
      startTimeoutMs: 500,
      pollMs: 50,
    });
    await expect(sup.start()).rejects.toThrow(/healthy/);
    expect(sup.state).toBe("failed");
  });
});

describe("resolveAppFile", () => {
  it("serves files inside the web build only", () => {
    expect(resolveAppFile("/", "/srv/web")).toBe("/srv/web/index.html");
    expect(resolveAppFile("/assets/a.js", "/srv/web")).toBe("/srv/web/assets/a.js");
    expect(resolveAppFile("/../secret", "/srv/web")).toBeNull();
    expect(resolveAppFile("/%2e%2e/%2e%2e/etc/passwd", "/srv/web")).toBeNull();
  });
});
