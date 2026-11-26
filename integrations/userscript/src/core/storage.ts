// Credentials live in Tampermonkey storage (GM_*), which pages cannot read. They are never put in
// localStorage/sessionStorage. Without GM_* (unsupported manager) they are kept in memory only.

declare const GM_getValue: ((key: string, fallback?: unknown) => unknown) | undefined;
declare const GM_setValue: ((key: string, value: unknown) => void) | undefined;
declare const GM_deleteValue: ((key: string) => void) | undefined;

const memory = new Map<string, unknown>();

function gmGet(key: string): unknown {
  return typeof GM_getValue === "function" ? GM_getValue(key, null) : memory.get(key) ?? null;
}

function gmSet(key: string, value: unknown): void {
  if (typeof GM_setValue === "function") GM_setValue(key, value);
  else memory.set(key, value);
}

function gmDelete(key: string): void {
  if (typeof GM_deleteValue === "function") GM_deleteValue(key);
  else memory.delete(key);
}

export interface Credentials {
  deviceId: string;
  credential: string;
}

export const storage = {
  credentials(): Credentials | null {
    const raw = gmGet("nexus.credentials");
    if (raw && typeof raw === "object" && "deviceId" in raw && "credential" in raw) {
      const c = raw as Credentials;
      if (typeof c.deviceId === "string" && typeof c.credential === "string") return c;
    }
    return null;
  },
  setCredentials(c: Credentials): void {
    gmSet("nexus.credentials", c);
  },
  clearCredentials(): void {
    gmDelete("nexus.credentials");
  },
  /** Stable per-tab id (survives reloads of this tab, not shared with other tabs). Not a secret. */
  tabKey(): string {
    let key = sessionStorage.getItem("nexus.tabKey");
    if (!key || !/^[A-Za-z0-9_-]{8,64}$/.test(key)) {
      const bytes = new Uint8Array(12);
      crypto.getRandomValues(bytes);
      key = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
      sessionStorage.setItem("nexus.tabKey", key);
    }
    return key;
  },
  /** The request this tab was working on, so a reload can report it as uncertain (never resend it). */
  inflight(): string | null {
    return sessionStorage.getItem("nexus.inflight");
  },
  setInflight(requestId: string | null): void {
    if (requestId) sessionStorage.setItem("nexus.inflight", requestId);
    else sessionStorage.removeItem("nexus.inflight");
  },
};
