import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { z } from "zod";
import { useBridgeAuth } from "../store/bridgeAuth";
import { bridgeFetch } from "./client";
import {
  AdapterSchema,
  BrowserProfilesSchema,
  DeviceSchema,
  DiagnosticsSchema,
  PairingCodeSchema,
  PairingSchema,
  RequestSummarySchema,
  SubmitResultSchema,
  TabSchema,
  ValidationSchema,
} from "./schemas";

export const bridgeKeys = {
  all: ["bridge"] as const,
  tabs: ["bridge", "tabs"] as const,
  tab: (id: string) => ["bridge", "tab", id] as const,
  devices: ["bridge", "devices"] as const,
  adapters: ["bridge", "adapters"] as const,
  profiles: ["bridge", "profiles"] as const,
  pairing: ["bridge", "pairing"] as const,
  diagnostics: ["bridge", "diagnostics"] as const,
  requests: (status: string) => ["bridge", "requests", status] as const,
};

function useEnabled(): boolean {
  return Boolean(useBridgeAuth((s) => s.token));
}

export function useDiagnostics() {
  return useQuery({
    queryKey: bridgeKeys.diagnostics,
    queryFn: () => bridgeFetch("/v1/diagnostics", DiagnosticsSchema),
    enabled: useEnabled(),
    retry: false,
  });
}

export function useTabs() {
  return useQuery({
    queryKey: bridgeKeys.tabs,
    queryFn: async () => (await bridgeFetch("/v1/tabs", z.object({ tabs: z.array(TabSchema) }))).tabs,
    enabled: useEnabled(),
  });
}

export function useTabDetail(tabId: string | null) {
  return useQuery({
    queryKey: bridgeKeys.tab(tabId ?? ""),
    queryFn: () => bridgeFetch(`/v1/tabs/${tabId}`, TabSchema.extend({ queued_requests: z.array(RequestSummarySchema) })),
    enabled: useEnabled() && Boolean(tabId),
  });
}

export function useDevices() {
  return useQuery({
    queryKey: bridgeKeys.devices,
    queryFn: async () => (await bridgeFetch("/v1/devices", z.object({ devices: z.array(DeviceSchema) }))).devices,
    enabled: useEnabled(),
  });
}

export function useAdapters() {
  return useQuery({
    queryKey: bridgeKeys.adapters,
    queryFn: async () => (await bridgeFetch("/v1/adapters", z.object({ adapters: z.array(AdapterSchema) }))).adapters,
    enabled: useEnabled(),
  });
}

export function usePairing() {
  return useQuery({ queryKey: bridgeKeys.pairing, queryFn: () => bridgeFetch("/v1/pairing", PairingSchema), enabled: useEnabled() });
}

export function useUncertainRequests() {
  return useQuery({
    queryKey: bridgeKeys.requests("uncertain"),
    queryFn: async () =>
      (await bridgeFetch("/v1/requests?status=uncertain", z.object({ requests: z.array(RequestSummarySchema) }))).requests,
    enabled: useEnabled(),
  });
}

// ---------------------------------------------------------------- mutations

export function useCreatePairingCode() {
  return useMutation({ mutationFn: () => bridgeFetch("/v1/pairing/code", PairingCodeSchema, { method: "POST" }) });
}

export function useRevokeDevice() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => bridgeFetch(`/v1/devices/${id}/revoke`, z.object({ revoked: z.boolean() }), { method: "POST" }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: bridgeKeys.devices });
      void qc.invalidateQueries({ queryKey: bridgeKeys.tabs });
    },
  });
}

export function useRotateDevice() {
  return useMutation({
    mutationFn: (id: string) => bridgeFetch(`/v1/devices/${id}/rotate`, z.object({ rotated: z.boolean(), delivered: z.boolean() }), { method: "POST" }),
  });
}

export function useResumeTab() {
  return useMutation({ mutationFn: (tabId: string) => bridgeFetch(`/v1/tabs/${tabId}/resume`, TabSchema, { method: "POST" }) });
}

export function useFocusTab() {
  return useMutation({
    mutationFn: (tabId: string) => bridgeFetch(`/v1/tabs/${tabId}/focus`, z.object({ method: z.enum(["cdp", "attention"]) }), { method: "POST" }),
  });
}

export function useSendPrompt() {
  return useMutation({
    mutationFn: (body: { tab_id: string; text: string; idempotency_key: string }) =>
      bridgeFetch("/v1/requests", SubmitResultSchema, { method: "POST", body }),
  });
}

export function useRunCommand() {
  return useMutation({
    mutationFn: ({ tabId, name, args, wait }: { tabId: string; name: string; args?: Record<string, unknown>; wait?: boolean }) =>
      bridgeFetch(`/v1/tabs/${tabId}/commands${wait ? "?wait=true" : ""}`, SubmitResultSchema, {
        method: "POST",
        body: { name, args: args ?? {} },
      }),
  });
}

export function useCancelRequest() {
  return useMutation({
    mutationFn: (requestId: string) =>
      bridgeFetch(`/v1/requests/${requestId}/cancel`, z.object({ request: RequestSummarySchema }), { method: "POST" }),
  });
}

export function useReorderQueue() {
  return useMutation({
    mutationFn: ({ tabId, ids }: { tabId: string; ids: string[] }) =>
      bridgeFetch(`/v1/tabs/${tabId}/queue/reorder`, TabSchema, { method: "POST", body: { request_ids: ids } }),
  });
}

export function useValidateAdapter() {
  return useMutation({ mutationFn: (yaml: string) => bridgeFetch("/v1/adapters/validate", ValidationSchema, { method: "POST", body: { yaml } }) });
}

export function useSaveAdapter() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, yaml }: { id: string; yaml: string }) =>
      bridgeFetch(`/v1/adapters/${id}`, AdapterSchema.extend({ pushed_to_tabs: z.number() }), { method: "PUT", body: { yaml } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: bridgeKeys.adapters }),
  });
}

export function useResetAdapter() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => bridgeFetch(`/v1/adapters/${id}/override`, AdapterSchema.extend({ pushed_to_tabs: z.number() }), { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: bridgeKeys.adapters }),
  });
}

export function useConfirmTerms() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, confirmed }: { id: string; confirmed: boolean }) =>
      bridgeFetch(`/v1/adapters/${id}/terms`, AdapterSchema, { method: "POST", body: { confirmed } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: bridgeKeys.adapters }),
  });
}

export function useLaunchBrowser() {
  return useMutation({
    mutationFn: (url: string | null) =>
      bridgeFetch(
        "/v1/browser/launch",
        z.object({ launched: z.boolean(), cdp_url: z.string().optional(), error: z.string().optional(), warning: z.string().optional() }),
        { method: "POST", body: { url } },
      ),
  });
}

export function useBrowserProfiles() {
  return useQuery({
    queryKey: bridgeKeys.profiles,
    queryFn: () => bridgeFetch("/v1/browser/profiles", BrowserProfilesSchema),
    enabled: useEnabled(),
    refetchInterval: 5000,
  });
}

const ProfileRef = z.object({ id: z.string(), name: z.string(), port: z.number() });

export function useCreateProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => bridgeFetch("/v1/browser/profiles", ProfileRef, { method: "POST", body: { name } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: bridgeKeys.profiles }),
  });
}

export function useRenameProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) =>
      bridgeFetch(`/v1/browser/profiles/${id}`, ProfileRef, { method: "PUT", body: { name } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: bridgeKeys.profiles }),
  });
}

export function useDeleteProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => bridgeFetch(`/v1/browser/profiles/${id}`, z.object({ removed: z.boolean() }), { method: "DELETE" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: bridgeKeys.profiles }),
  });
}

export function useSetProfileAccount() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, account }: { id: string; account: string }) =>
      bridgeFetch(`/v1/browser/profiles/${id}/account`, z.object({ account: z.string() }), { method: "PUT", body: { account } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: bridgeKeys.profiles }),
  });
}

export function useCloseProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => bridgeFetch(`/v1/browser/profiles/${id}/close`, z.object({ closed: z.boolean() }), { method: "POST", body: {} }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: bridgeKeys.profiles }),
  });
}

export function useLaunchProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, url }: { id: string; url: string | null }) =>
      bridgeFetch(
        `/v1/browser/profiles/${id}/launch`,
        z.object({ launched: z.boolean(), cdp_url: z.string().optional(), error: z.string().optional(), warning: z.string().optional() }),
        { method: "POST", body: { url } },
      ),
    onSuccess: () => void qc.invalidateQueries({ queryKey: bridgeKeys.profiles }),
  });
}

export function useSetProfileGuard() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, enabled, url }: { id: string; enabled: boolean; url: string }) =>
      bridgeFetch(`/v1/browser/profiles/${id}/guard`, z.object({ enabled: z.boolean(), url: z.string() }), { method: "PUT", body: { enabled, url } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: bridgeKeys.profiles }),
  });
}
