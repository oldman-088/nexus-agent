import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { api } from "../backend/api/client";
import { RunStatus } from "../backend/api/schemas";
import { useSession } from "../backend/store/session";
import { DefinitionSchema, type Definition } from "./model";

export const WorkflowSchema = z.object({
  id: z.string(),
  name: z.string(),
  description: z.string(),
  revision: z.number(),
  latest_version: z.number(),
  created_at: z.number(),
  updated_at: z.number(),
});
export type Workflow = z.infer<typeof WorkflowSchema>;

export const WorkflowDetailSchema = z.object({
  workflow: WorkflowSchema,
  draft: DefinitionSchema,
  versions: z.array(z.object({ version: z.number(), note: z.string(), created_at: z.number() })),
});
export type WorkflowDetail = z.infer<typeof WorkflowDetailSchema>;

export const IssueSchema = z.object({ code: z.string(), message: z.string(), node_id: z.string().nullable(), edge_id: z.string().nullable() });
export type Issue = z.infer<typeof IssueSchema>;

export const NodeRecordSchema = z.object({
  status: z.enum(["running", "waiting", "completed", "failed", "skipped", "cancelled"]),
  approval_id: z.string().optional(),
  output_preview: z.string().optional(),
  error: z.object({ code: z.string(), message: z.string() }).optional(),
});
export type NodeRecord = z.infer<typeof NodeRecordSchema>;

export const WorkflowRunSchema = z.object({
  id: z.string(),
  workflow_id: z.string(),
  version: z.number().nullable(),
  status: RunStatus,
  input: z.string(),
  output: z.string().nullable(),
  error: z.object({ code: z.string(), message: z.string() }).nullable(),
  nodes: z.record(z.string(), NodeRecordSchema),
  created_at: z.number(),
});
export type WorkflowRun = z.infer<typeof WorkflowRunSchema>;

const useSignedIn = () => useSession((s) => s.phase === "signed_in");

export function useWorkflows() {
  return useQuery({ queryKey: ["workflows"], queryFn: async () => (await api("/workflows", z.object({ workflows: z.array(WorkflowSchema) }))).workflows, enabled: useSignedIn() });
}
export function useWorkflow(id: string | undefined) {
  return useQuery({ queryKey: ["workflow", id], queryFn: () => api(`/workflows/${id}`, WorkflowDetailSchema), enabled: useSignedIn() && Boolean(id), staleTime: Infinity, gcTime: 0 });
}
export function useTemplates() {
  return useQuery({
    queryKey: ["workflow-templates"],
    queryFn: async () => (await api("/workflow-templates", z.object({ templates: z.array(z.object({ key: z.string(), definition: DefinitionSchema })) }))).templates,
    enabled: useSignedIn(),
  });
}
/** Server-side validation of the (unsaved) definition; the key is the definition itself. */
export function useIssues(definition: Definition | null, workflowId: string) {
  return useQuery({
    queryKey: ["workflow-issues", workflowId, definition],
    queryFn: async () => (await api("/workflows/validate", z.object({ issues: z.array(IssueSchema) }), { method: "POST", body: { definition, workflow_id: workflowId } })).issues,
    enabled: useSignedIn() && definition !== null,
    placeholderData: (previous) => previous,
    gcTime: 30_000,
  });
}
export function useWorkflowRun(runId: string | null) {
  return useQuery({
    queryKey: ["workflow-run", runId],
    queryFn: async () => (await api(`/workflow-runs/${runId}`, z.object({ run: WorkflowRunSchema }))).run,
    enabled: useSignedIn() && Boolean(runId),
    // events refresh this immediately; the interval only covers a dropped socket
    refetchInterval: (q) => (q.state.data && ["completed", "failed", "cancelled"].includes(q.state.data.status) ? false : 3000),
  });
}

export function useCreateWorkflow() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; description?: string; definition?: Definition }) => api("/workflows", WorkflowSchema, { method: "POST", body }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["workflows"] }),
  });
}
export function useDeleteWorkflow() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api(`/workflows/${id}`, z.null(), { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["workflows"] }),
  });
}
export const saveDraft = (id: string, body: { name: string; description: string; definition: Definition; revision: number }) =>
  api(`/workflows/${id}`, WorkflowSchema, { method: "PUT", body });
export const publishWorkflow = (id: string, note: string) => api(`/workflows/${id}/publish`, z.object({ version: z.number() }), { method: "POST", body: { note } });
export const startRun = (id: string, input: string, version: number | null) =>
  api(`/workflows/${id}/runs`, z.object({ run_id: z.string() }), { method: "POST", body: { input, version } });
export const loadVersion = async (id: string, version: number) =>
  (await api(`/workflows/${id}/versions/${version}`, z.object({ definition: DefinitionSchema }))).definition;
