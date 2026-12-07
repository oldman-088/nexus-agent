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

export interface ResumeRecord {
  requestId: string;
  baselineTexts: string[];
  /** Epoch ms after which the request is given up. */
  deadline: number;
  startedAt: number;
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
  /**
   * What a reload needs to carry on with a request the page already accepted: the replies that existed before it
   * was sent (so the new answer can be told apart) and when it must give up. Kept per tab, never the prompt text.
   */
  resume(): ResumeRecord | null {
    try {
      const raw = sessionStorage.getItem("nexus.resume");
      const rec = raw ? (JSON.parse(raw) as ResumeRecord) : null;
      if (!rec || typeof rec.requestId !== "string" || !Array.isArray(rec.baselineTexts) || typeof rec.deadline !== "number") return null;
      return rec;
    } catch {
      return null;
    }
  },
  setResume(rec: ResumeRecord | null): void {
    try {
      if (rec) sessionStorage.setItem("nexus.resume", JSON.stringify(rec));
      else sessionStorage.removeItem("nexus.resume");
    } catch {
      /* storage full or blocked: the request then ends as uncertain on a reload, as before */
    }
  },
  /** Results the page finished while the bridge connection was down: sent as soon as it is back. */
  pendingResults(): unknown[] {
    try {
      const raw = sessionStorage.getItem("nexus.pendingResults");
      const list = raw ? (JSON.parse(raw) as unknown) : [];
      return Array.isArray(list) ? list : [];
    } catch {
      return [];
    }
  },
  setPendingResults(list: unknown[]): void {
    try {
      if (list.length > 0) sessionStorage.setItem("nexus.pendingResults", JSON.stringify(list));
      else sessionStorage.removeItem("nexus.pendingResults");
    } catch {
      /* storage full or blocked: such a result is lost, and the bridge ends the request as uncertain */
    }
  },
  setInflight(requestId: string | null): void {
    if (requestId) sessionStorage.setItem("nexus.inflight", requestId);
    else sessionStorage.removeItem("nexus.inflight");
  },
};
