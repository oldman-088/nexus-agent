import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { useSession } from "../store/session";
import { api } from "./client";
import {
  BusMessageSchema,
  CapacitySchema,
  ExportResultSchema,
  MissionDetailSchema,
  MissionSchema,
  OrgMapSchema,
  PrDetailSchema,
  PullRequestSchema,
  TaskSchema,
  TeamSchema,
} from "./teamSchemas";

export const tkeys = {
  teams: ["teams"] as const,
  missions: ["missions"] as const,
  mission: (id: string) => ["mission", id] as const,
  prs: (mission: string | null, status: string | null) => ["prs", mission, status] as const,
  pr: (id: string) => ["pr", id] as const,
  messages: (mission: string) => ["messages", mission] as const,
  orgMap: ["org-map"] as const,
  emergency: ["emergency"] as const,
};

const useSignedIn = () => useSession((s) => s.phase === "signed_in");

/** `includeTemporary` also returns the teams formed for single missions (the live monitor needs them). */
export function useTeams(includeTemporary = false) {
  return useQuery({ queryKey: includeTemporary ? [...tkeys.teams, "all"] : tkeys.teams, queryFn: async () => (await api(includeTemporary ? "/teams?include_temporary=true" : "/teams", z.object({ teams: z.array(TeamSchema) }))).teams, enabled: useSignedIn() });
}
export function useMissions() {
  return useQuery({ queryKey: tkeys.missions, queryFn: async () => (await api("/missions", z.object({ missions: z.array(MissionSchema) }))).missions, enabled: useSignedIn() });
}
/** The missions started from one manager chat. Live: every mission event refreshes the ["missions"] queries. */
export function useConversationMissions(conversationId: string | null) {
  return useQuery({
    queryKey: ["missions", "conversation", conversationId] as const,
    queryFn: async () => (await api(`/missions?conversation_id=${conversationId}`, z.object({ missions: z.array(MissionSchema) }))).missions,
    enabled: useSignedIn() && Boolean(conversationId),
  });
}
export function useMission(id: string | null | undefined) {
  return useQuery({ queryKey: tkeys.mission(id ?? ""), queryFn: () => api(`/missions/${id}`, MissionDetailSchema), enabled: useSignedIn() && Boolean(id) });
}
export function usePullRequests(mission: string | null = null, status: string | null = null) {
  return useQuery({
    queryKey: tkeys.prs(mission, status),
    queryFn: async () => (await api(`/pull-requests?${new URLSearchParams({ ...(mission ? { mission_id: mission } : {}), ...(status ? { status } : {}) })}`, z.object({ pull_requests: z.array(PullRequestSchema) }))).pull_requests,
    enabled: useSignedIn(),
  });
}
export function usePullRequest(id: string | null) {
  return useQuery({ queryKey: tkeys.pr(id ?? ""), queryFn: () => api(`/pull-requests/${id}`, PrDetailSchema), enabled: useSignedIn() && Boolean(id) });
}
export function useBusMessages(mission: string | null | undefined) {
  return useQuery({
    queryKey: tkeys.messages(mission ?? ""),
    queryFn: async () => (await api(`/messages?mission_id=${mission}&limit=300`, z.object({ messages: z.array(BusMessageSchema) }))).messages,
    enabled: useSignedIn() && Boolean(mission),
  });
}
export function useOrgMap() {
  return useQuery({ queryKey: tkeys.orgMap, queryFn: () => api("/org-map", OrgMapSchema), enabled: useSignedIn() });
}
export function useEmergency() {
  return useQuery({ queryKey: tkeys.emergency, queryFn: () => api("/system/emergency-stop", z.object({ engaged: z.boolean() })), enabled: useSignedIn() });
}

export interface TeamInput {
  name: string;
  description: string;
  pattern: string;
  limits: Record<string, number>;
  members: Array<{ agent_id: string; role: string; capabilities: string[] }>;
}

export function useSaveTeam(id?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: TeamInput) => (id ? api(`/teams/${id}`, TeamSchema, { method: "PUT", body }) : api("/teams", TeamSchema, { method: "POST", body })),
    onSuccess: () => void qc.invalidateQueries({ queryKey: tkeys.teams }),
  });
}
export function useDeleteTeam() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api(`/teams/${id}`, z.null(), { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: tkeys.teams }),
  });
}
export function useCapacity() {
  return useQuery({ queryKey: ["team-capacity"] as const, queryFn: () => api("/team-capacity", CapacitySchema), enabled: useSignedIn(), staleTime: 30_000 });
}
export function useCreateMission() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { team_id: string; title: string; objective: string; auto_approve_plan: boolean; import_path?: string; mode?: "parallel" | "sequential"; formation?: "fixed" | "auto"; required_checks?: string[]; conversation_id?: string; limits?: Record<string, number> }) => api("/missions", MissionSchema, { method: "POST", body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: tkeys.missions }),
  });
}

export type MissionAction = "approve-plan" | "pause" | "resume" | "cancel";
export function useMissionAction(missionId: string) {
  return useMutation({
    mutationFn: (v: { action: MissionAction | "reject-plan" | "answer"; reason?: string; answer?: string; acknowledge?: boolean }) => {
      const body =
        v.action === "reject-plan" ? { reason: v.reason ?? "" }
        : v.action === "answer" ? { answer: v.answer ?? "" }
        : v.action === "approve-plan" && v.acknowledge ? { acknowledge_excluded: true }
        : undefined;
      return api(`/missions/${missionId}/${v.action}`, MissionSchema, { method: "POST", body });
    },
  });
}
export function useExportMission(missionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api(`/missions/${missionId}/export`, ExportResultSchema, { method: "POST" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: tkeys.mission(missionId) }),
  });
}
export function useTaskAction(missionId: string) {
  return useMutation({
    mutationFn: (v: { taskId: string; action: "retry" | "reassign"; agentId?: string }) =>
      api(`/missions/${missionId}/tasks/${v.taskId}/${v.action}`, TaskSchema, { method: "POST", body: v.action === "reassign" ? { agent_id: v.agentId } : undefined }),
  });
}
export function useSendDirective(missionId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (content: string) => api("/messages", BusMessageSchema, { method: "POST", body: { kind: "topic", topic: `mission:${missionId}`, content } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: tkeys.messages(missionId) }),
  });
}
export function useSetEmergency() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { engaged: boolean; reason?: string }) => api("/system/emergency-stop", z.object({ engaged: z.boolean() }), { method: "POST", body: v }),
    onSuccess: () => void qc.invalidateQueries(),
  });
}
export function useStopAgent() {
  return useMutation({ mutationFn: (agentId: string) => api(`/agents/${agentId}/stop`, z.object({ tasks: z.number(), runs: z.number() }), { method: "POST" }) });
}
