import { useQuery } from "@tanstack/react-query";
import { z } from "zod";
import { api, backendUrl, refreshSession } from "../backend/api/client";
import { useSession } from "../backend/store/session";

export const ArtifactSchema = z.object({ id: z.string(), run_id: z.string(), path: z.string(), name: z.string(), size: z.number(), sha256: z.string(), content_type: z.string(), created_at: z.number() });
export type Artifact = z.infer<typeof ArtifactSchema>;

export const TerminalEntrySchema = z.object({ at: z.number(), kind: z.string(), command: z.string(), output: z.string(), exit_code: z.number(), duration_ms: z.number().optional(), timed_out: z.boolean().optional() });
export type TerminalEntry = z.infer<typeof TerminalEntrySchema>;

export const WorkspaceSchema = z.object({
  run_id: z.string(),
  agent_id: z.string().nullable(),
  status: z.string(),
  terminal: z.array(TerminalEntrySchema),
  todos: z.array(z.object({ text: z.string(), done: z.boolean() })),
  git: z.object({ branch: z.string(), commits: z.array(z.object({ sha: z.string(), at: z.number(), subject: z.string() })), status: z.array(z.string()), diff: z.string(), history: z.string() }),
  files: z.array(z.object({ path: z.string(), size: z.number() })),
  artifacts: z.array(ArtifactSchema),
  updated_at: z.number(),
});
export type Workspace = z.infer<typeof WorkspaceSchema>;

const SummarySchema = z.object({ run_id: z.string(), agent_id: z.string().nullable(), status: z.string(), input: z.string(), updated_at: z.number() });

const useSignedIn = () => useSession((s) => s.phase === "signed_in");

export function useWorkspaces() {
  return useQuery({ queryKey: ["workspaces"], queryFn: async () => (await api("/workspaces", z.object({ workspaces: z.array(SummarySchema) }))).workspaces, enabled: useSignedIn() });
}
export function useWorkspace(runId: string | undefined) {
  return useQuery({ queryKey: ["workspace", runId], queryFn: () => api(`/workspaces/${runId}`, WorkspaceSchema), enabled: useSignedIn() && Boolean(runId) });
}
export function useFile(runId: string, path: string | null, version: number) {
  return useQuery({
    queryKey: ["workspace-file", runId, path, version],
    queryFn: () => api(`/workspaces/${runId}/file?path=${encodeURIComponent(path ?? "")}`, z.object({ path: z.string(), size: z.number(), binary: z.boolean(), content: z.string(), truncated: z.boolean() })),
    enabled: useSignedIn() && Boolean(path),
  });
}
export function useSandboxStatus() {
  return useQuery({
    queryKey: ["sandbox-status"],
    queryFn: () => api("/system/sandbox", z.object({ available: z.boolean(), reason: z.string(), limits: z.object({ memory: z.string(), disk_mb: z.number(), timeout_s: z.number() }) })),
    enabled: useSignedIn(),
  });
}

/** Artifacts need the session token, so they are fetched and handed over as a blob. */
export async function artifactBlob(id: string): Promise<Blob> {
  const get = (): Promise<Response> => fetch(`${backendUrl()}/api/v1/artifacts/${id}/content`, { headers: { Authorization: `Bearer ${useSession.getState().access ?? ""}` } });
  let resp = await get();
  if (resp.status === 401 && (await refreshSession())) resp = await get();
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
  return resp.blob();
}
