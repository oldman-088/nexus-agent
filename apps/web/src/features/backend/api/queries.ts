import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo } from "react";
import { z } from "zod";
import { type TemplateCatalog, mergeCatalog } from "../../agents/templates";
import { useSession } from "../store/session";
import { api } from "./client";
import {
  AgentSchema,
  type AgentSpec,
  ApprovalSchema,
  AuditEntrySchema,
  ConnectionSchema,
  ConnectionStatusSchema,
  ConversationDetailSchema,
  ConversationSchema,
  DashboardSchema,
  DiffSchema,
  EventWireSchema, type EventWire,
  RunSchema,
  ToolSchema,
  VersionSchema,
} from "./schemas";

export const keys = {
  agents: ["agents"] as const,
  agent: (id: string) => ["agent", id] as const,
  versions: (id: string) => ["agent", id, "versions"] as const,
  diff: (id: string, a: number, b: number) => ["agent", id, "diff", a, b] as const,
  connections: ["connections"] as const,
  connStatus: (id: string) => ["connection", id, "status"] as const,
  bridgeTabs: ["connections", "bridge-tabs"] as const,
  conversations: (agentId: string | null, q: string, trash: boolean) => ["conversations", agentId, q, trash] as const,
  conversation: (id: string) => ["conversation", id] as const,
  runs: (agentId: string | null, status: string | null) => ["runs", agentId, status] as const,
  run: (id: string) => ["run", id] as const,
  runEvents: (id: string) => ["run", id, "events"] as const,
  approvals: (status: string) => ["approvals", status] as const,
  dashboard: ["dashboard"] as const,
  tools: ["tools"] as const,
  audit: ["audit"] as const,
};

const useSignedIn = () => useSession((s) => s.phase === "signed_in");

export function useAgents() {
  // Agents can be made elsewhere (another window, the API); a page that needs them asks again when it opens.
  return useQuery({ queryKey: keys.agents, queryFn: async () => (await api("/agents", z.object({ agents: z.array(AgentSchema) }))).agents, enabled: useSignedIn(), refetchOnMount: "always" });
}
export function useAgent(id: string | undefined) {
  return useQuery({ queryKey: keys.agent(id ?? ""), queryFn: () => api(`/agents/${id}`, AgentSchema), enabled: useSignedIn() && Boolean(id) });
}
export function useVersions(id: string | undefined) {
  return useQuery({ queryKey: keys.versions(id ?? ""), queryFn: async () => (await api(`/agents/${id}/versions`, z.object({ versions: z.array(VersionSchema) }))).versions, enabled: useSignedIn() && Boolean(id) });
}
export function useDiff(id: string | undefined, a: number | null, b: number | null) {
  return useQuery({ queryKey: keys.diff(id ?? "", a ?? 0, b ?? 0), queryFn: () => api(`/agents/${id}/diff?a=${a}&b=${b}`, DiffSchema), enabled: useSignedIn() && Boolean(id) && a !== null && b !== null });
}
export function useTools() {
  return useQuery({ queryKey: keys.tools, queryFn: async () => (await api("/tools", z.object({ tools: z.array(ToolSchema) }))).tools, enabled: useSignedIn(), staleTime: 300_000 });
}
export function useTemplateCatalog(): TemplateCatalog {
  const remote = useQuery({
    queryKey: ["agent-templates"] as const,
    queryFn: () =>
      api(
        "/agent-templates",
        z.object({
          templates: z.array(z.object({ id: z.string(), color: z.string(), tools: z.array(z.string()), limits: z.record(z.string(), z.number()), requires_sandbox: z.boolean().optional() })),
          team_profiles: z.array(z.object({ id: z.string(), manager: z.string(), worker: z.string(), reviewer: z.string(), worker_role: z.string() })),
        }),
      ),
    enabled: useSignedIn(),
    staleTime: 300_000,
    retry: false,
  });
  return useMemo(() => mergeCatalog(remote.data), [remote.data]);
}
export function useConnections() {
  return useQuery({ queryKey: keys.connections, queryFn: () => api("/connections", z.object({ connections: z.array(ConnectionSchema), api_enabled: z.boolean() })), enabled: useSignedIn() });
}
export function useConnectionStatus(id: string) {
  return useQuery({ queryKey: keys.connStatus(id), queryFn: () => api(`/connections/${id}/status`, ConnectionStatusSchema), enabled: useSignedIn(), refetchInterval: 15_000 });
}
export function useBackendBridgeTabs() {
  return useQuery({ queryKey: keys.bridgeTabs, queryFn: () => api("/connections/bridge/tabs", z.object({ available: z.boolean(), tabs: z.array(z.object({ tab_id: z.string(), adapter_id: z.string(), page_title: z.string(), page_url: z.string(), state: z.string(), connected: z.boolean() }).passthrough()) })), enabled: useSignedIn() });
}
export function useLocalModels(baseUrl: string) {
  return useQuery({ queryKey: ["local-models", baseUrl], queryFn: () => api(`/connections/local/models?base_url=${encodeURIComponent(baseUrl)}`, z.object({ available: z.boolean(), models: z.array(z.string()) })), enabled: useSignedIn(), retry: false });
}
export function useConversations(agentId: string | null, q: string, trash: boolean) {
  return useQuery({ queryKey: keys.conversations(agentId, q, trash), queryFn: async () => (await api(`/conversations?${new URLSearchParams({ ...(agentId ? { agent_id: agentId } : {}), q, trash: String(trash) })}`, z.object({ conversations: z.array(ConversationSchema) }))).conversations, enabled: useSignedIn() });
}
export function useConversation(id: string | null) {
  return useQuery({ queryKey: keys.conversation(id ?? ""), queryFn: () => api(`/conversations/${id}`, ConversationDetailSchema), enabled: useSignedIn() && Boolean(id) });
}
export function useRuns(agentId: string | null, status: string | null) {
  return useQuery({ queryKey: keys.runs(agentId, status), queryFn: async () => (await api(`/runs?${new URLSearchParams({ ...(agentId ? { agent_id: agentId } : {}), ...(status ? { status } : {}), limit: "100" })}`, z.object({ runs: z.array(RunSchema) }))).runs, enabled: useSignedIn() });
}
export function useRun(id: string | undefined) {
  return useQuery({ queryKey: keys.run(id ?? ""), queryFn: () => api(`/runs/${id}`, z.object({ run: RunSchema, approvals: z.array(ApprovalSchema) })), enabled: useSignedIn() && Boolean(id) });
}
const EVENT_PAGE = 1000;

/** Every event of a run. The backend answers in pages: stopping at the first one would silently lose the newest. */
export async function allRunEvents(id: string): Promise<EventWire[]> {
  const all: EventWire[] = [];
  for (;;) {
    const after = all.at(-1)?.seq ?? 0; // the server pages by the global id, not by the run's sequence
    const page = (await api(`/runs/${id}/events?after=${after}&limit=${EVENT_PAGE}`, z.object({ events: z.array(EventWireSchema) }))).events;
    all.push(...page);
    if (page.length < EVENT_PAGE) return all;
  }
}

export function useRunEvents(id: string | undefined) {
  return useQuery({ queryKey: keys.runEvents(id ?? ""), queryFn: () => allRunEvents(id ?? ""), enabled: useSignedIn() && Boolean(id) });
}
export function useApprovals(status = "pending") {
  return useQuery({ queryKey: keys.approvals(status), queryFn: async () => (await api(`/approvals?status=${status}`, z.object({ approvals: z.array(ApprovalSchema) }))).approvals, enabled: useSignedIn() });
}
export function useDashboard() {
  return useQuery({ queryKey: keys.dashboard, queryFn: () => api("/dashboard", DashboardSchema), enabled: useSignedIn() });
}
const AuditPageSchema = z.object({ entries: z.array(AuditEntrySchema), next: z.string().nullable() });
/** Newest first, a page at a time: ``hasNextPage`` says that older entries exist. */
export function useAudit() {
  return useInfiniteQuery({
    queryKey: keys.audit,
    queryFn: ({ pageParam }) => api(`/audit?limit=100${pageParam ? `&before=${encodeURIComponent(pageParam)}` : ""}`, AuditPageSchema),
    initialPageParam: "",
    getNextPageParam: (last) => last.next ?? undefined,
    enabled: useSignedIn(),
  });
}

// ------------------------------------------------------------------------------------------ mutations
export function useSaveAgent(id?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { spec: Partial<AgentSpec> & { name: string }; note?: string }) =>
      id ? api(`/agents/${id}`, AgentSchema, { method: "PUT", body: { spec: v.spec, note: v.note ?? "" } }) : api("/agents", AgentSchema, { method: "POST", body: v.spec }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["agents"] }).then(() => qc.invalidateQueries({ queryKey: ["agent"] })),
  });
}
export function useAgentAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (v: { id: string; action: "clone" | "enable" | "disable" | "delete" }) => {
      if (v.action === "clone") return api(`/agents/${v.id}/clone`, AgentSchema, { method: "POST" });
      if (v.action === "delete") return api(`/agents/${v.id}`, z.null(), { method: "DELETE" });
      return api(`/agents/${v.id}/enabled`, AgentSchema, { method: "POST", body: { enabled: v.action === "enable" } });
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["agents"] }),
  });
}
export function useCreateConnection() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { kind: string; name: string; config: Record<string, unknown>; api_key?: string; terms_confirmed?: boolean }) => api("/connections", ConnectionSchema, { method: "POST", body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: keys.connections }),
  });
}
export function useConnectionAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; remove?: boolean; enabled?: boolean }) =>
      v.remove ? api(`/connections/${v.id}`, z.null(), { method: "DELETE" }) : api(`/connections/${v.id}`, ConnectionSchema, { method: "PATCH", body: { enabled: v.enabled } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: keys.connections }),
  });
}
export function useSetApiEnabled() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (enabled: boolean) => api("/connections/settings/api", z.object({ api_enabled: z.boolean() }), { method: "PUT", body: { enabled } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: keys.connections }),
  });
}
export const PoliciesSchema = z.object({ policies: z.record(z.string(), z.string()), allowed: z.record(z.string(), z.array(z.string())), defaults: z.record(z.string(), z.string()) });
export function useApprovalPolicies() {
  return useQuery({ queryKey: ["approval-policies"] as const, queryFn: () => api("/approval-policies", PoliciesSchema), enabled: useSignedIn() });
}
export function useSetApprovalPolicy() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { category: string; value: string }) => api("/approval-policies", z.object({ policies: z.record(z.string(), z.string()) }), { method: "PUT", body: { policies: { [v.category]: v.value } } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["approval-policies"] }),
  });
}
export const QualitySettingsSchema = z.object({ required_checks: z.array(z.string()), check_merge_result: z.boolean(), fake_secrets: z.array(z.string()) });
export type QualitySettings = z.infer<typeof QualitySettingsSchema>;
export function useQualitySettings() {
  return useQuery({ queryKey: ["quality-settings"] as const, queryFn: () => api("/quality-settings", QualitySettingsSchema), enabled: useSignedIn() });
}
export function useSaveQualitySettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: QualitySettings) => api("/quality-settings", QualitySettingsSchema, { method: "PUT", body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["quality-settings"] }),
  });
}
export function usePullModel() {
  return useMutation({ mutationFn: (v: { name: string; base_url: string }) => api("/connections/local/pull", z.object({ status: z.string() }), { method: "POST", body: v }) });
}
export function useCreateConversation() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (agentId: string) => api("/conversations", ConversationSchema, { method: "POST", body: { agent_id: agentId } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["conversations"] }),
  });
}
export function useSendMessage() {
  return useMutation({ mutationFn: (v: { conversationId: string; text: string }) => api(`/conversations/${v.conversationId}/messages`, SendResultSchema, { method: "POST", body: { text: v.text } }) });
}
/** A message either starts a chat run, or (automatic delegation) the manager turned it into a mission. */
const SendResultSchema = z.object({
  run: RunSchema.nullable(),
  delegation: z.object({ decision: z.string(), mission: z.object({ id: z.string() }).passthrough() }).nullable().default(null),
});
export function useSetAutoDelegate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { conversationId: string; on: boolean }) => api(`/conversations/${v.conversationId}/settings`, ConversationSchema, { method: "PUT", body: { auto_delegate: v.on } }),
    onSuccess: (_d, v) => {
      void qc.invalidateQueries({ queryKey: ["conversation", v.conversationId] });
      void qc.invalidateQueries({ queryKey: ["conversations"] });
    },
  });
}
export function useConversationAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { id: string; action: "trash" | "restore" }) => api(`/conversations/${v.id}/${v.action}`, ConversationSchema, { method: "POST" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["conversations"] }),
  });
}
export function useRunAction() {
  return useMutation({
    mutationFn: (v: { id: string; action: "cancel" | "resume"; resend?: boolean; recover?: boolean }): Promise<unknown> =>
      v.action === "cancel"
        ? api(`/runs/${v.id}/cancel`, z.unknown(), { method: "POST" })
        : api(`/runs/${v.id}/resume`, z.unknown(), { method: "POST", body: { resend: v.resend ?? false, recover: v.recover ?? false } }),
  });
}
export function useDecide() {
  return useMutation({
    mutationFn: (v: { id: string; approve: boolean; reason?: string }) => api(`/approvals/${v.id}/${v.approve ? "approve" : "reject"}`, ApprovalSchema, { method: "POST", body: { reason: v.reason ?? "" } }),
  });
}
export async function exportConversation(id: string): Promise<unknown> {
  return api(`/conversations/${id}/export`, z.unknown());
}
