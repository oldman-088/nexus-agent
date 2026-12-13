import { isAdapter } from "../security/messages";
import { originAllowed } from "../security/origin";
import type { Adapter, AgentState, Condition, InboundMessage, OutboundMessage } from "../types";
import { READ_ONLY, runCommand } from "./agentCommands";
import { BridgeClient, CLOSE } from "./bridgeClient";
import { toResultError } from "./errors";
import { logger } from "./logger";
import { type AgentMonitor, computeAgentState, detectCondition, isAgentPage } from "./pageState";
import { flashTitle, hidePanel, showMessage, showPairing } from "./panel";
import { type ActiveRequest, handlePrompt, type PageContext, resumePrompt } from "./requestManager";
import { type ResumeRecord, storage } from "./storage";

export interface ConnectorOptions {
  bridgeUrl: string;
  version: string;
}

/** Glue between the bridge client, the page reporter, prompt handling and agent commands. */
export class Connector {
  private readonly client: BridgeClient;
  private adapter: Adapter | null = null;
  private active: ActiveRequest | null = null;
  private pendingResume: ResumeRecord | null = null;
  private lastReport = "";
  private reporter: ReturnType<typeof setInterval> | null = null;
  private observer: MutationObserver | null = null;
  private readonly monitor: AgentMonitor = { lastBusyAt: 0, submittedAt: 0 };
  private readonly tabKey = storage.tabKey();

  constructor(private readonly opts: ConnectorOptions) {
    document.documentElement.dataset.nexusTab = this.tabKey;
    this.client = new BridgeClient(opts.bridgeUrl, {
      onOpen: () => this.sayHello(),
      onMessage: (msg) => this.onMessage(msg),
      onClose: (code, welcomed) => this.onClose(code, welcomed),
    });
  }

  start(): void {
    this.client.connect();
  }

  private send(msg: OutboundMessage): void {
    if (msg.type !== "result") {
      this.client.send(msg);
      return;
    }
    // A finished answer must not be lost with the connection: it stays stored until the bridge has taken it.
    storage.setPendingResults([...storage.pendingResults(), msg]);
    if (this.client.connected) this.deliver(msg);
    else logger.warn("result kept until the bridge connection is back", { request: msg.request_id });
  }

  private deliver(msg: OutboundMessage): void {
    const same = JSON.stringify(msg);
    this.client.send(msg, () => storage.setPendingResults(storage.pendingResults().filter((m) => JSON.stringify(m) !== same)));
  }

  private flushPendingResults(): void {
    for (const msg of storage.pendingResults() as OutboundMessage[]) this.deliver(msg);
  }

  private sayHello(): void {
    const creds = storage.credentials();
    const inflight = storage.inflight();
    const resume = storage.resume();
    // A request the page had already accepted is carried on after a reload; anything else is reported as uncertain.
    const pending = storage.pendingResults() as Array<{ request_id?: string }>;
    const pendingId = pending.find((m) => typeof m.request_id === "string")?.request_id;
    const canResume = Boolean(inflight && resume && resume.requestId === inflight && Date.now() < resume.deadline);
    const resuming = canResume || Boolean(pendingId);
    this.pendingResume = canResume ? resume : null;
    this.send({
      type: "hello",
      script_version: this.opts.version,
      page_origin: location.origin,
      page_url: location.href.slice(0, 2000),
      page_title: document.title.slice(0, 300),
      tab_key: this.tabKey,
      ...(creds ? { device_id: creds.deviceId, credential: creds.credential } : {}),
      ...(inflight || pendingId ? { inflight_request_id: (inflight ?? pendingId) as string } : {}),
      ...(resuming ? { resuming: true } : {}),
    });
    if (!resuming) storage.setResume(null);
    if (inflight && !resuming && !pendingId) {
      // Reported once; the bridge decides. The request is never resubmitted from here.
      storage.setInflight(null);
      this.send({ type: "event", kind: "uncertain_submission", detail: inflight });
    }
  }

  private onClose(code: number, welcomed: boolean): number | null {
    switch (code) {
      case CLOSE.NOT_REGISTERED:
      case CLOSE.REVOKED:
        storage.clearCredentials();
        if (code === CLOSE.REVOKED) showMessage("NEXUS access revoked", "This browser was disconnected from NEXUS. Pair it again from the app.");
        return 1000;
      case CLOSE.BAD_CREDENTIAL:
        if (!welcomed) storage.clearCredentials(); // rejected at hello: the stored credential is not valid any more
        return 1000;
      case CLOSE.ORIGIN_REFUSED:
        showMessage("NEXUS cannot use this page", "This site is not enabled in NEXUS (or its terms confirmation is missing).");
        return 60_000;
      case CLOSE.SCRIPT_TOO_OLD: {
        const http = this.opts.bridgeUrl.replace(/^ws/, "http").replace(/\/v1\/userscript$/, "");
        showMessage("Update the NEXUS userscript", "This userscript version is too old for the bridge.", {
          href: `${http}/userscript/nexus.user.js`,
          label: "Install the update",
        });
        return null;
      }
      case CLOSE.REPLACED:
        return 300_000;
      default:
        return this.client.nextBackoff();
    }
  }

  private onMessage(msg: InboundMessage): void {
    switch (msg.type) {
      case "pairing_required":
        showPairing((code) => this.send({ type: "pair", code, device_name: navigator.userAgent.includes("Firefox") ? "Firefox" : "Chrome" }));
        break;
      case "pair_failed":
        showPairing(
          (code) => this.send({ type: "pair", code, device_name: "Browser" }),
          msg.reason === "bad_code" ? "That code is not right." : "The code expired. Create a new one in the app.",
        );
        break;
      case "paired":
        storage.setCredentials({ deviceId: msg.device_id, credential: msg.credential });
        hidePanel();
        this.sayHello();
        break;
      case "welcome":
        this.setAdapter(msg.adapter);
        hidePanel();
        this.startReporter();
        this.flushPendingResults();
        this.resumeAfterReload();
        break;
      case "adapter":
        this.setAdapter(msg.adapter);
        this.lastReport = "";
        break;
      case "prompt":
        void this.runPrompt(msg.request_id, msg.text, msg.timeout_ms);
        break;
      case "command":
        void this.runCommand(msg);
        break;
      case "resumed":
        this.lastReport = ""; // report the current page state again, even if unchanged
        this.report();
        break;
      case "attention":
        flashTitle();
        break;
      case "rotate":
        storage.setCredentials({ deviceId: msg.device_id, credential: msg.credential });
        break;
      case "heartbeat_ack":
        break;
    }
  }

  private setAdapter(adapter: Adapter): void {
    if (!isAdapter(adapter) || !originAllowed(adapter, location.origin)) {
      logger.warn("adapter refused for this origin");
      this.adapter = null;
      return;
    }
    this.adapter = adapter;
  }

  private context(): PageContext {
    return {
      adapter: () => {
        if (!this.adapter) throw new Error("no adapter");
        return this.adapter;
      },
      send: (m) => this.send(m),
      reportCondition: () => this.report(),
    };
  }

  /** The page reloaded while a request was being answered: keep reading the answer. Nothing is sent to the page. */
  private resumeAfterReload(): void {
    const rec = this.pendingResume;
    this.pendingResume = null;
    if (!rec || !this.adapter || this.active) return;
    const active: ActiveRequest = { requestId: rec.requestId, cancelled: false };
    this.active = active;
    this.monitor.submittedAt = Date.now();
    void resumePrompt(this.context(), active, rec).finally(() => {
      if (this.active === active) this.active = null;
      this.report();
    });
  }

  private async runPrompt(requestId: string, text: string, timeoutMs: number): Promise<void> {
    if (!this.adapter) {
      this.send({ type: "result", request_id: requestId, ok: false, error: { code: "COMMAND_FAILED", message: "No adapter for this page." } });
      return;
    }
    if (this.active) this.active.cancelled = true; // only one request per tab
    const active: ActiveRequest = { requestId, cancelled: false };
    this.active = active;
    this.monitor.submittedAt = Date.now();
    await handlePrompt(this.context(), active, text, timeoutMs);
    if (this.active === active) this.active = null;
    this.report();
  }

  private async runCommand(msg: Extract<InboundMessage, { type: "command" }>): Promise<void> {
    if (!this.adapter) {
      this.send({ type: "result", request_id: msg.request_id, ok: false, error: { code: "COMMAND_FAILED", message: "No adapter for this page." } });
      return;
    }
    const isBackground = READ_ONLY.has(msg.name) || msg.name === "stop";
    const active: ActiveRequest = isBackground ? { requestId: msg.request_id, cancelled: false } : this.claim(msg.request_id);
    try {
      const data = await runCommand(this.context(), active, msg.name, msg.args, {
        onSubmitted: () => {
          this.monitor.submittedAt = Date.now();
        },
        stopActive: () => {
          if (this.active) this.active.cancelled = true;
        },
      });
      this.send({ type: "result", request_id: msg.request_id, ok: true, data });
    } catch (err) {
      this.send({ type: "result", request_id: msg.request_id, ok: false, error: toResultError(err) });
    } finally {
      if (!isBackground && this.active === active) this.active = null;
      this.report();
    }
  }

  private claim(requestId: string): ActiveRequest {
    if (this.active) this.active.cancelled = true;
    this.active = { requestId, cancelled: false };
    return this.active;
  }

  // ------------------------------------------------------------------ page reporter
  private startReporter(): void {
    if (this.reporter) return;
    this.reporter = setInterval(() => this.report(), 1000);
    let pending = false;
    this.observer = new MutationObserver(() => {
      if (pending) return;
      pending = true;
      setTimeout(() => {
        pending = false;
        this.report();
      }, 150);
    });
    this.observer.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "style", "class"] });
    this.report();
  }

  private report(): void {
    if (!this.adapter || !this.client.connected) return;
    const { condition, reason } = detectCondition(this.adapter);
    const agentState: AgentState | null = isAgentPage(this.adapter)
      ? computeAgentState(this.adapter, this.monitor, condition, Date.now())
      : null;
    const key = `${condition}|${reason ?? ""}|${agentState ?? ""}|${location.href}|${document.title}`;
    if (key === this.lastReport) return;
    this.lastReport = key;
    this.send({
      type: "state",
      condition: condition as Condition,
      reason,
      agent_state: agentState,
      page_url: location.href.slice(0, 2000),
      page_title: document.title.slice(0, 300),
    });
    if (condition === "waiting_for_user") {
      showMessage("NEXUS is waiting for you", "Please handle the check on this page yourself, then press Resume in NEXUS.");
    } else if (condition === "ok") {
      hidePanel();
    }
  }
}
