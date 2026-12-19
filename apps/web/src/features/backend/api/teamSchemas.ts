import { z } from "zod";

// Teams, missions, tasks, pull requests, the message bus.

export const PATTERNS = ["sequential", "hierarchical", "parallel", "selector"] as const;
export type Pattern = (typeof PATTERNS)[number];

export const TeamMemberSchema = z.object({
  id: z.string(),
  agent_id: z.string(),
  agent_name: z.string(),
  avatar_color: z.string(),
  role: z.string(),
  capabilities: z.array(z.string()),
  position: z.number(),
});
export type TeamMember = z.infer<typeof TeamMemberSchema>;

export const TeamSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  pattern: z.enum(PATTERNS),
  limits: z.record(z.string(), z.number()),
  kind: z.enum(["permanent", "temporary"]).optional(),
  mission_id: z.string().nullable().optional(),
  created_at: z.number(),
  members: z.array(TeamMemberSchema),
});
export type Team = z.infer<typeof TeamSchema>;

export const MISSION_STATUSES = ["planning", "awaiting_clarification", "awaiting_plan_approval", "running", "running_with_blocked_tasks", "recovering", "needs_intervention", "paused", "aggregating", "completed", "completed_with_warnings", "failed", "cancelled"] as const;
export const ImportInfoSchema = z.object({
  source: z.string(),
  kind: z.string(),
  files: z.number(),
  excluded: z.array(z.object({ path: z.string(), reason: z.string() })),
});
export const ExportResultSchema = z.object({ kind: z.string(), location: z.string(), branch: z.string().optional() });

export const MissionSchema = z.object({
  id: z.string(),
  team_id: z.string(),
  title: z.string(),
  objective: z.string(),
  status: z.enum(MISSION_STATUSES),
  auto_approve_plan: z.boolean(),
  import: ImportInfoSchema.nullish(),
  exported: ExportResultSchema.nullish(),
  /** Set when the merged parts failed the checks and the re-plan limit was used up. */
  integration_failure: z.object({ report: z.string(), replans: z.number() }).nullish(),
  limits: z.record(z.string(), z.number()),
  plan_warnings: z.array(z.string()),
  conversation_id: z.string().nullable().optional(),
  formation: z.enum(["fixed", "auto"]).optional(),
  formed: z.record(z.string(), z.unknown()).nullable().optional(),
  squad_reports: z.record(z.string(), z.string()).optional(),
  plan_revision: z.number(),
  clarification: z.string().nullable(),
  run_id: z.string().nullable(),
  summary: z.string().nullable(),
  error: z.object({ code: z.string(), message: z.string() }).nullable(),
  repo_path: z.string(),
  pause_reason: z.string().nullable(),
  replans: z.number(),
  created_at: z.number(),
  started_at: z.number().nullable(),
  finished_at: z.number().nullable(),
});
export type Mission = z.infer<typeof MissionSchema>;
export type MissionStatus = Mission["status"];

export const TASK_STATUSES = ["pending", "running", "unresolved", "completed", "failed", "replaced", "cancelled"] as const;
export const TaskSchema = z.object({
  id: z.string(),
  key: z.string(),
  title: z.string(),
  description: z.string(),
  role: z.string(),
  status: z.enum(TASK_STATUSES),
  /** Finer than `status`: ready, waiting_dependency, blocked, retrying (older servers omit it). */
  state: z.string().optional(),
  assigned_agent_id: z.string().nullable(),
  attempts: z.number(),
  error: z.object({ code: z.string(), message: z.string() }).nullable(),
  branch: z.string().nullable(),
  pr_id: z.string().nullable(),
  generation: z.number(),
  depends_on: z.array(z.string()),
  started_at: z.number().nullable(),
  finished_at: z.number().nullable(),
});
export type Task = z.infer<typeof TaskSchema>;

export const PullRequestSchema = z.object({
  id: z.string(),
  mission_id: z.string(),
  task_id: z.string(),
  number: z.number(),
  branch: z.string(),
  base: z.string(),
  title: z.string(),
  body: z.string(),
  status: z.enum(["open", "approved", "changes_requested", "merged", "closed", "conflict"]),
  additions: z.number(),
  deletions: z.number(),
  files: z.array(z.string()),
  verdict: z.string().nullable(),
  merge_commit: z.string().nullable(),
  author_agent_id: z.string().nullable(),
  created_at: z.number(),
  merged_at: z.number().nullable(),
});
export type PullRequest = z.infer<typeof PullRequestSchema>;

/** One request of a mission whose outcome is unknown, and what is being done about it. */
export const RecoverySchema = z.object({
  id: z.string(),
  operation_id: z.string(),
  task_id: z.string().nullable(),
  state: z.enum(["waiting", "checking", "released", "needs_intervention", "closed"]),
  decision: z.string().nullable(),
  checks: z.number(),
  max_checks: z.number(),
  next_check_at: z.number().nullable(),
  last_checked_at: z.number().nullable(),
});
export type Recovery = z.infer<typeof RecoverySchema>;

export const ScheduleSchema = z.object({
  mode: z.enum(["parallel", "sequential"]),
  concurrency: z.number(),
  workers: z.number(),
  profile_mb: z.number(),
  safe_concurrency: z.number(),
  rounds: z.array(z.object({ together: z.array(z.object({ key: z.string(), title: z.string() })), waiting: z.boolean() })),
  warnings: z.array(z.string()),
});
export type Schedule = z.infer<typeof ScheduleSchema>;
export const CapacitySchema = z.object({ profile_mb: z.number(), available_mb: z.number(), safe: z.number(), max_workers: z.number() });

export const MissionDetailSchema = z.object({
  /** What runs together and what waits. Older servers omit it. */
  schedule: ScheduleSchema.nullish(),
  /** Older servers omit it. */
  recovery: z.array(RecoverySchema).optional(),
  mission: MissionSchema,
  team: z.object({ id: z.string(), name: z.string(), pattern: z.string() }).nullable(),
  tasks: z.array(TaskSchema),
  pull_requests: z.array(PullRequestSchema),
  live: z.boolean(),
});

export const PrDetailSchema = z.object({
  pull_request: PullRequestSchema,
  diff: z.string(),
  reviews: z.array(
    z.object({ id: z.string(), reviewer_agent_id: z.string().nullable(), verdict: z.string(), summary: z.string(), comments: z.array(z.string()), round: z.number(), created_at: z.number() }),
  ),
});

export const BusMessageSchema = z.object({
  id: z.string(),
  kind: z.enum(["direct", "topic", "broadcast"]),
  sender_agent_id: z.string().nullable(),
  sender_user_id: z.string().nullable(),
  recipient_agent_id: z.string().nullable(),
  topic: z.string().nullable(),
  mission_id: z.string().nullable(),
  correlation_id: z.string(),
  content: z.string(),
  created_at: z.number(),
});
export type BusMessage = z.infer<typeof BusMessageSchema>;

export const OrgMapSchema = z.object({
  teams: z.array(TeamSchema),
  agents: z.array(z.object({ id: z.string(), name: z.string(), avatar_color: z.string(), enabled: z.boolean(), connection_id: z.string().nullable(), version: z.number(), role: z.string(), goal: z.string(), instructions: z.string() })),
  connections: z.array(z.object({ id: z.string(), name: z.string(), kind: z.string() })),
  active_missions: z.array(z.object({ id: z.string(), title: z.string(), status: z.string(), team_id: z.string() })),
});
