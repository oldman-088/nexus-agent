import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useLiveBrowser } from "@/features/live-browser/store/liveStore";
import { bridgeKeys } from "./api/queries";
import { AppEventSchema, BrowserProfilesSchema, type Tab } from "./api/schemas";
import { applyEvent } from "./hooks/useBridgeEvents";
import { isLoopbackUrl } from "./store/bridgeAuth";
import { queueDelta, useStreams } from "./store/streams";

const tab = (over: Partial<Tab> = {}): Tab => ({
  tab_id: "t1",
  device_id: "d1",
  adapter_id: "mock",
  origin: "http://127.0.0.1:4500",
  page_url: "http://127.0.0.1:4500/chat",
  page_title: "Mock",
  script_version: "0.3.0",
  state: "READY",
  agent_state: null,
  waiting_reason: null,
  connected: true,
  last_seen: 1,
  last_error: null,
  current_request_id: null,
  queue: [],
  ...over,
});

describe("applyEvent", () => {
  let qc: QueryClient;
  beforeEach(() => {
    qc = new QueryClient();
    useLiveBrowser.setState({ open: false, tabId: null, needsYou: false, reason: null });
  });

  it("updates only the changed tab in the cached list", () => {
    qc.setQueryData(bridgeKeys.tabs, [tab(), tab({ tab_id: "t2" })]);
    applyEvent(qc, { type: "tab.updated", ts: 1, payload: tab({ state: "BUSY" }) });
    const tabs = qc.getQueryData<Tab[]>(bridgeKeys.tabs);
    expect(tabs?.map((x) => x.state)).toEqual(["BUSY", "READY"]);
  });

  it("opens the live browser with the banner on waiting_for_user", () => {
    applyEvent(qc, { type: "browser.waiting_for_user", ts: 1, payload: { tab_id: "t1", reason: "verification" } });
    expect(useLiveBrowser.getState()).toMatchObject({ open: true, tabId: "t1", needsYou: true, reason: "verification" });
    applyEvent(qc, { type: "tab.updated", ts: 2, payload: tab({ state: "READY" }) });
    expect(useLiveBrowser.getState().needsYou).toBe(false);
  });

  it("removes tabs", () => {
    qc.setQueryData(bridgeKeys.tabs, [tab()]);
    applyEvent(qc, { type: "tab.removed", ts: 1, payload: { tab_id: "t1" } });
    expect(qc.getQueryData<Tab[]>(bridgeKeys.tabs)).toEqual([]);
  });
});

describe("streams", () => {
  it("keeps text per request id and applies offsets in one batch", async () => {
    vi.useFakeTimers();
    useStreams.setState({ entries: {} });
    queueDelta("r1", "t1", 0, "Hel");
    queueDelta("r2", "t2", 0, "Other");
    queueDelta("r1", "t1", 3, "lo");
    queueDelta("r1", "t1", 2, "LLO"); // rewrite from offset 2
    await vi.advanceTimersByTimeAsync(20);
    expect(useStreams.getState().entries.r1?.text).toBe("HeLLO");
    expect(useStreams.getState().entries.r2?.text).toBe("Other");
    vi.useRealTimers();
  });

  it("ignores a delta that would leave a gap", async () => {
    vi.useFakeTimers();
    useStreams.setState({ entries: {} });
    queueDelta("r1", "t1", 5, "x");
    await vi.advanceTimersByTimeAsync(20);
    expect(useStreams.getState().entries.r1).toBeUndefined();
    vi.useRealTimers();
  });
});

describe("schemas and helpers", () => {
  it("rejects unknown event types and bad payloads", () => {
    expect(AppEventSchema.safeParse({ type: "nope", ts: 1, payload: {} }).success).toBe(false);
    expect(AppEventSchema.safeParse({ type: "tab.updated", ts: 1, payload: { tab_id: 1 } }).success).toBe(false);
  });

  it("accepts only loopback bridge URLs", () => {
    expect(isLoopbackUrl("http://127.0.0.1:4317")).toBe(true);
    expect(isLoopbackUrl("http://localhost:4317")).toBe(true);
    expect(isLoopbackUrl("http://192.168.1.5:4317")).toBe(false);
    expect(isLoopbackUrl("https://example.com")).toBe(false);
  });
});

describe("request status ordering", () => {
  it("never moves a status backwards", () => {
    useStreams.setState({ entries: {} });
    const { setStatus } = useStreams.getState();
    setStatus("r9", "t1", "running", null);
    setStatus("r9", "t1", "queued", null); // late HTTP reply
    expect(useStreams.getState().entries.r9?.status).toBe("running");
    setStatus("r9", "t1", "completed", null);
    setStatus("r9", "t1", "running", null);
    expect(useStreams.getState().entries.r9?.status).toBe("completed");
  });
});

describe("browser profiles", () => {
  it("accepts the bridge answer and refuses one without a port", () => {
    const good = {
      chrome_found: true,
      profiles: [{ id: "default", name: "Default", is_default: true, port: 9333, running: false, managed: false, page_count: 0, tab_ids: [], guard: { enabled: false, url: "" } }],
    };
    expect(BrowserProfilesSchema.parse(good).profiles[0]?.id).toBe("default");
    const bad = { chrome_found: true, profiles: [{ ...good.profiles[0], port: undefined }] };
    expect(BrowserProfilesSchema.safeParse(bad).success).toBe(false);
  });
});
