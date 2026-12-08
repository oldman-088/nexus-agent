import { z } from "zod";

// Runtime validation for everything the NEXUS backend returns.

export const TokenPairSchema = z.object({ access_token: z.string(), refresh_token: z.string(), expires_in: z.number() });

export const MeSchema = z.object({
  user: z.object({ id: z.string(), email: z.string(), display_name: z.string() }),
  organization: z.object({ id: z.string(), name: z.string(), settings: z.record(z.string(), z.unknown()) }),
  role: z.enum(["owner", "admin", "member", "viewer"]),
  permissions: z.array(z.string()),
});
export type Me = z.infer<typeof MeSchema>;

export const LimitsSchema = z.object({ max_steps: z.number(), timeout_s: z.number(), max_tool_calls: z.number() });

export const AgentSpecSchema = z.object({
  name: z.string(),
  description: z.string(),
  role: z.string(),
  specialization: z.string().default(""),
  skills: z.array(z.string()).default([]),
  responsibilities: z.string().default(""),
  goal: z.string(),
  instructions: z.string(),
  runtime: z.enum(["native", "autogen"]),
  connection_id: z.string().nullable(),
  fallback_connection_ids: z.array(z.string()).default([]),
  model_settings: z.object({ model: z.string().nullable(), max_tokens: z.number().nullable() }),
  tools: z.array(z.string()),
  tool_config: z.record(z.string(), z.record(z.string(), z.unknown())),
  approval_tools: z.array(z.string()),
  limits: LimitsSchema,
  permissions: z.record(z.string(), z.unknown()),
  // the agent's own retry rules; without this line a save through the form would silently drop them
  retry_policy: z.record(z.string(), z.unknown()).default({}),
  avatar_color: z.string(),
  // versions saved before Phase 6 have no middleware
  middleware: z.object({ blocked_terms: z.array(z.string()), summarize_after_chars: z.number().nullable() }).default({ blocked_terms: [], summarize_after_chars: null }),
});
export type AgentSpec = z.infer<typeof AgentSpecSchema>;

export const AgentSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  avatar_color: z.string(),
  enabled: z.boolean(),
  current_version: z.number(),
  spec: AgentSpecSchema,
  created_at: z.number(),
  updated_at: z.number(),
});
export type Agent = z.infer<typeof AgentSchema>;

export const VersionSchema = z.object({
  id: z.string(),
  version: z.number(),
  note: z.string(),
  created_by: z.string().nullable(),
  created_at: z.number(),
  spec: AgentSpecSchema,
});
export const DiffSchema = z.object({
  from: z.number(),
  to: z.number(),
  changes: z.array(z.object({ field: z.string(), before: z.unknown(), after: z.unknown() })),
});

export const ConnectionKind = z.enum(["browser_session", "local", "api", "custom"]);
export const ConnectionSchema = z.object({
  id: z.string(),
  kind: ConnectionKind,
  name: z.string(),
  enabled: z.boolean(),
  config: z.record(z.string(), z.unknown()),
  has_credential: z.boolean(),
  terms_confirmed_at: z.number().nullable(),
  created_at: z.number(),
});
export type Connection = z.infer<typeof ConnectionSchema>;

const Support = z.enum(["supported", "partial", "unsupported", "not_verified"]);
export const ConnectionStatusSchema = z.object({
  health: z.object({ state: z.enum(["ok", "busy", "waiting_for_user", "degraded", "unavailable", "not_configured"]), detail: z.string(), queue: z.number().nullable() }),
  capabilities: z
    .object({
      streaming: Support,
      native_tool_calling: Support,
      structured_output: Support,
      multimodal_input: Support,
      usage_reporting: Support,
      agent_mode: Support,
      max_concurrency: z.number(),
      max_prompt_chars: z.number(),
    })
    .nullable(),
});
export type ConnectionStatus = z.infer<typeof ConnectionStatusSchema>;

export const ConversationSchema = z.object({
  id: z.string(),
  agent_id: z.string(),
  title: z.string(),
  settings: z.object({ auto_delegate: z.boolean() }).default({ auto_delegate: false }),
  created_at: z.number(),
  updated_at: z.number(),
  deleted_at: z.number().nullable(),
});
export type Conversation = z.infer<typeof ConversationSchema>;

export const MessageSchema = z.object({
  id: z.string(),
  role: z.enum(["user", "assistant"]),
  content: z.string(),
  run_id: z.string().nullable(),
  created_at: z.number(),
  meta: z.record(z.string(), z.unknown()),
});
export type Message = z.infer<typeof MessageSchema>;

export const RunStatus = z.enum(["queued", "running", "waiting_approval", "paused", "completed", "failed", "cancelled"]);
export type RunStatusT = z.infer<typeof RunStatus>;
export const RunSchema = z.object({
  id: z.string(),
  agent_id: z.string().nullable(),
  agent_version_id: z.string().nullable(),
  conversation_id: z.string().nullable(),
  connection_id: z.string().nullable(),
  status: RunStatus,
  input: z.string(),
  output: z.string().nullable(),
  error: z.object({ code: z.string(), message: z.string() }).nullable(),
  step: z.number(),
  pending: z.record(z.string(), z.unknown()).nullable(),
  created_at: z.number(),
  started_at: z.number().nullable(),
  finished_at: z.number().nullable(),
});
export type Run = z.infer<typeof RunSchema>;

export const ConversationDetailSchema = z.object({
  conversation: ConversationSchema,
  messages: z.array(MessageSchema),
  active_run: RunSchema.nullable(),
  runs: z.array(RunSchema),
});

export const ApprovalSchema = z.object({
  id: z.string(),
  run_id: z.string(),
  agent_id: z.string(),
  tool: z.string(),
  input: z.record(z.string(), z.unknown()),
  status: z.enum(["pending", "approved", "rejected", "expired"]),
  requested_at: z.number(),
  decided_at: z.number().nullable(),
  reason: z.string(),
});
export type Approval = z.infer<typeof ApprovalSchema>;

export const EventWireSchema = z.object({
  seq: z.number().nullable(),
  event_id: z.string(),
  event_version: z.number(),
  organization_id: z.string(),
  run_id: z.string().nullable(),
  task_id: z.string().nullable(),
  agent_id: z.string().nullable(),
  correlation_id: z.string().nullable(),
  sequence: z.number(),
  event_type: z.string(),
  timestamp: z.string(),
  source_runtime: z.string(),
  payload: z.record(z.string(), z.unknown()),
});
export type EventWire = z.infer<typeof EventWireSchema>;

export const DashboardSchema = z.object({
  agents: z.number(),
  agents_enabled: z.number(),
  connections: z.number(),
  runs_total: z.number(),
  runs_by_status: z.record(z.string(), z.number()),
  pending_approvals: z.number(),
  events: z.number(),
  missions_total: z.number(),
  missions_by_status: z.record(z.string(), z.number()),
  pull_requests_open: z.number(),
  pull_requests_merged: z.number(),
});

export const ToolSchema = z.object({ name: z.string(), description: z.string(), input_schema: z.record(z.string(), z.unknown()), requires_approval: z.boolean(), risk: z.string() });
export const AuditEntrySchema = z.object({
  id: z.string(),
  action: z.string(),
  target_type: z.string(),
  target_id: z.string(),
  actor_user_id: z.string().nullable(),
  actor_agent_id: z.string().nullable(),
  details: z.record(z.string(), z.unknown()),
  created_at: z.number(),
});
