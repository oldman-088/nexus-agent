import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { toast } from "@/components/ui/Toast";
import { useSession } from "../store/session";
import { api } from "./client";

export const MemorySchema = z.object({ id: z.string(), scope: z.string(), scope_id: z.string(), content: z.string(), source: z.string(), embedder: z.string(), created_at: z.number(), expires_at: z.number().nullable(), score: z.number().optional() });
export const MemorySettingsSchema = z.object({ retention_days: z.record(z.string(), z.number()), embedding_connection_id: z.string().nullable().optional(), embedding_model: z.string(), embedder: z.string() });
export const BaseSchema = z.object({ id: z.string(), name: z.string(), description: z.string(), documents: z.number() });
export const DocumentSchema = z.object({ id: z.string(), name: z.string(), chars: z.number(), chunks: z.number(), created_at: z.number() });
export const HitSchema = z.object({ source: z.object({ document_id: z.string(), document: z.string(), chunk: z.number() }), score: z.number(), text: z.string() });
export const ServerSchema = z.object({
  id: z.string(), name: z.string(), slug: z.string(), transport: z.enum(["http", "stdio"]), url: z.string(), enabled: z.boolean(),
  status: z.string(), detail: z.string(), checked_at: z.number().nullable(),
  tools: z.array(z.object({ name: z.string(), registry_name: z.string(), description: z.string(), input_schema: z.record(z.string(), z.unknown()) })),
});
export type McpServer = z.infer<typeof ServerSchema>;
export const ScheduleSchema = z.object({
  id: z.string(), name: z.string(), kind: z.enum(["once", "interval", "cron"]), cron: z.string(), interval_s: z.number(), timezone: z.string(),
  start_at: z.number().nullable(), end_at: z.number().nullable(), max_runs: z.number().nullable(), retry_max: z.number(), retry_delay_s: z.number(),
  notify_on_failure: z.boolean(), target_type: z.enum(["agent", "workflow"]), target_id: z.string(), input: z.string(), enabled: z.boolean(), run_count: z.number(), next_run_at: z.number().nullable(),
});
export type Schedule = z.infer<typeof ScheduleSchema>;
export const CalendarItemSchema = z.object({ schedule_id: z.string(), name: z.string(), at: z.number(), status: z.string(), run_id: z.string().nullable() });
export const NotificationSchema = z.object({ id: z.string(), kind: z.string(), params: z.record(z.string(), z.unknown()), link: z.string(), read: z.boolean(), created_at: z.number() });
const Stats = z.object({ count: z.number(), average: z.number().nullable(), p50: z.number().nullable(), p95: z.number().nullable() });
export const MetricsSchema = z.object({
  days: z.number(),
  truncated: z.boolean(),
  runs: z.object({ total: z.number(), by_status: z.record(z.string(), z.number()), success_rate: z.number().nullable(), duration_ms: Stats, per_day: z.array(z.object({ day: z.string(), runs: z.number() })) }),
  tools: z.array(Stats.extend({ tool: z.string(), failed: z.number() })),
  connections: z.array(z.object({ connection_id: z.string(), name: z.string(), kind: z.string(), latency_ms: Stats, usage: z.record(z.string(), z.number()).nullable() })),
  waiting_for_user_ms: Stats.extend({ total: z.number() }),
  pending_approvals: z.number(),
  queue_depth: z.number(),
});
export type Metrics = z.infer<typeof MetricsSchema>;

const useSignedIn = () => useSession((s) => s.phase === "signed_in");

/** A GET query whose key starts with `platform`, so one invalidation refreshes everything after a change. */
export function usePlatform<S extends z.ZodTypeAny>(path: string, schema: S, enabled = true, refetchInterval?: number) {
  return useQuery({ queryKey: ["platform", path], queryFn: () => api(path, schema), enabled: useSignedIn() && enabled, refetchInterval });
}

/** Any change: call the endpoint, show errors, refresh. */
export function usePlatformAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { path: string; method?: string; body?: unknown }) => api(v.path, z.unknown(), { method: v.method ?? "POST", body: v.body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["platform"] }),
    onError: (e) => toast("danger", e.message),
  });
}
