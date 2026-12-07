import { z } from "zod";

// Runtime validation for everything that comes from the bridge (HTTP and WebSocket).

export const TAB_STATES = [
  "DISCONNECTED",
  "PAIRING_REQUIRED",
  "CONNECTING",
  "CONNECTED",
  "AUTHENTICATED",
  "READY",
  "BUSY",
  "WAITING_FOR_USER",
  "RATE_LIMITED",
  "SESSION_EXPIRED",
  "PROVIDER_UNAVAILABLE",
  "ERROR",
] as const;
export const TabStateSchema = z.enum(TAB_STATES);
export type TabState = z.infer<typeof TabStateSchema>;

export const AGENT_STATES = [
  "ready",
  "generating",
  "idle",
  "keep_working_visible",
  "tool_call_limit",
  "pr_ready",
  "needs_human",
  "offline",
] as const;
export const AgentStateSchema = z.enum(AGENT_STATES);

export const TabEventSchema = z.object({ ts: z.number(), kind: z.string(), detail: z.string().nullable() });

export const TabSchema = z.object({
  tab_id: z.string(),
  device_id: z.string(),
  adapter_id: z.string(),
  origin: z.string(),
  page_url: z.string(),
  page_title: z.string(),
  script_version: z.string(),
  state: TabStateSchema,
  agent_state: AgentStateSchema.nullable(),
  waiting_reason: z.string().nullable(),
  connected: z.boolean(),
  last_seen: z.number().nullable(),
  last_error: z.string().nullable(),
  current_request_id: z.string().nullable(),
  queue: z.array(z.string()),
  events: z.array(TabEventSchema).optional(),
});
export type Tab = z.infer<typeof TabSchema>;

export const ErrorSchema = z.object({ code: z.string(), message: z.string() });

export const RequestSummarySchema = z.object({
  request_id: z.string(),
  idempotency_key: z.string(),
  tab_id: z.string(),
  kind: z.enum(["prompt", "command"]),
  command: z.string().nullable(),
  status: z.enum(["queued", "running", "completed", "failed", "cancelled", "uncertain"]),
  prompt_chars: z.number(),
  content_chars: z.number(),
  error: ErrorSchema.nullable(),
  created_at: z.number(),
  started_at: z.number().nullable(),
  finished_at: z.number().nullable(),
  duration_ms: z.number(),
});
export type RequestSummary = z.infer<typeof RequestSummarySchema>;

export const NormalizedResponseSchema = z.object({
  request_id: z.string(),
  idempotency_key: z.string(),
  connection_id: z.string().nullable(),
  kind: z.literal("browser_session"),
  provider_instance: z.string().nullable(),
  status: z.enum(["completed", "failed", "cancelled", "uncertain", "running"]),
  content: z.string(),
  data: z.record(z.string(), z.unknown()).nullable(),
  attachments: z.array(z.unknown()),
  usage: z.null(),
  error: ErrorSchema.nullable(),
  duration_ms: z.number(),
});
export type NormalizedResponse = z.infer<typeof NormalizedResponseSchema>;

export const SubmitResultSchema = z.object({
  request: RequestSummarySchema,
  duplicate: z.boolean(),
  response: NormalizedResponseSchema.nullable(),
});

export const DeviceSchema = z.object({
  device_id: z.string(),
  name: z.string(),
  created_at: z.number(),
  last_seen_at: z.number().nullable(),
  connected_tabs: z.number(),
  script_versions: z.array(z.string()),
});
export type Device = z.infer<typeof DeviceSchema>;

const SupportSchema = z.enum(["supported", "partial", "unsupported", "not_verified"]);

export const AdapterSchema = z.object({
  id: z.string(),
  name: z.string(),
  enabled: z.boolean(),
  real_provider: z.boolean(),
  origins: z.array(z.string()),
  overridden: z.boolean(),
  capabilities: z.record(z.string(), z.union([SupportSchema, z.number()])),
  terms_confirmed_at: z.number().nullable(),
  terms_origins: z.array(z.string()),
  terms_required: z.boolean(),
  usable: z.boolean(),
  yaml: z.string(),
});
export type AdapterInfo = z.infer<typeof AdapterSchema>;

export const PairingSchema = z.object({
  active: z.boolean(),
  expires_at: z.number().nullable(),
  waiting_tabs: z.number(),
});

export const PairingCodeSchema = z.object({ code: z.string(), expires_at: z.number(), ttl_s: z.number() });

export const DiagnosticsSchema = z.object({
  bridge_version: z.string(),
  uptime_s: z.number(),
  port: z.number(),
  min_script_version: z.string(),
  devices: z.number(),
  tabs: z.number(),
  connected_tabs: z.number(),
  allowed_page_origins: z.array(z.string()),
  live_view: z.object({ configured: z.boolean(), reachable: z.boolean() }),
});

export const ValidationSchema = z.object({
  valid: z.boolean(),
  message: z.string().optional(),
  errors: z.array(z.object({ path: z.string(), message: z.string() })),
});

export const SelectorReportSchema = z.object({
  passed: z.boolean(),
  condition: z.string(),
  selectors: z.record(z.string(), z.object({ selector: z.string(), count: z.number(), visible: z.number(), valid: z.boolean() })),
});
export type SelectorReport = z.infer<typeof SelectorReportSchema>;

// ---------------------------------------------------------------- app event stream

const Envelope = <T extends string, P extends z.ZodTypeAny>(type: T, payload: P) =>
  z.object({ type: z.literal(type), ts: z.number(), payload });

export const AppEventSchema = z.discriminatedUnion("type", [
  Envelope("hello", z.object({ bridge_version: z.string() })),
  Envelope("tab.updated", TabSchema),
  Envelope("tab.removed", z.object({ tab_id: z.string() })),
  Envelope("request.updated", RequestSummarySchema),
  Envelope("request.delta", z.object({ request_id: z.string(), tab_id: z.string(), offset: z.number(), text: z.string() })),
  Envelope("request.uncertain_reported", z.object({ tab_id: z.string(), request_id: z.string() })),
  Envelope("pairing.updated", PairingSchema),
  Envelope("device.updated", z.object({ device_id: z.string() })),
  Envelope("device.revoked", z.object({ device_id: z.string() })),
  Envelope("adapter.updated", z.object({ adapter_id: z.string() })),
  Envelope("browser.connected", z.object({ tab_id: z.string() })),
  Envelope("browser.disconnected", z.object({ tab_id: z.string() })),
  Envelope("browser.waiting_for_user", z.object({ tab_id: z.string(), reason: z.string().nullable() })),
  Envelope("browser.resumed", z.object({ tab_id: z.string() })),
  Envelope("browser.session.expired", z.object({ tab_id: z.string() })),
]);
export type AppEvent = z.infer<typeof AppEventSchema>;

export const BrowserProfileSchema = z.object({
  id: z.string(),
  name: z.string(),
  is_default: z.boolean(),
  account: z.string().optional().default(""),
  port: z.number(),
  running: z.boolean(),
  managed: z.boolean(),
  page_count: z.number(),
  tab_ids: z.array(z.string()),
  guard: z.object({
    enabled: z.boolean(),
    url: z.string(),
    last_action: z.string().nullable().optional(),
    last_alert: z.string().nullable().optional(),
    at: z.number().nullable().optional(),
  }),
});
export type BrowserProfile = z.infer<typeof BrowserProfileSchema>;

export const BrowserProfilesSchema = z.object({ profiles: z.array(BrowserProfileSchema), chrome_found: z.boolean() });
