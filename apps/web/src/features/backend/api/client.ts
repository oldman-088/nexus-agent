import type { z } from "zod";
import { refreshToken, useSession } from "../store/session";
import { TokenPairSchema } from "./schemas";

export const DEFAULT_BACKEND_URL = "http://127.0.0.1:4318";

export function backendUrl(): string {
  return window.nexusDesktop?.backend?.url ?? localStorage.getItem("nexus.backendUrl") ?? DEFAULT_BACKEND_URL;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

let refreshing: Promise<boolean> | null = null;

/** One refresh at a time: the refresh token rotates, so parallel refreshes would invalidate each other. */
export function refreshSession(): Promise<boolean> {
  refreshing ??= (async () => {
    const token = refreshToken();
    if (!token) return false;
    try {
      const resp = await fetch(`${backendUrl()}/api/v1/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: token }),
      });
      if (!resp.ok) {
        useSession.getState().setTokens(null);
        return false;
      }
      useSession.getState().setTokens(TokenPairSchema.parse(await resp.json()));
      return true;
    } catch {
      return false;
    } finally {
      setTimeout(() => (refreshing = null), 0);
    }
  })();
  return refreshing;
}

async function send(path: string, init: { method?: string; body?: unknown; signal?: AbortSignal; auth: boolean }): Promise<Response> {
  const token = useSession.getState().access;
  const headers: Record<string, string> = {};
  if (init.body !== undefined) headers["Content-Type"] = "application/json";
  if (init.auth && token) headers.Authorization = `Bearer ${token}`;
  try {
    return await fetch(`${backendUrl()}/api/v1${path}`, {
      method: init.method ?? "GET",
      headers,
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
      signal: init.signal,
    });
  } catch {
    throw new ApiError(0, "offline", "The backend is not reachable");
  }
}

export async function api<S extends z.ZodTypeAny>(
  path: string,
  schema: S,
  init: { method?: string; body?: unknown; signal?: AbortSignal; auth?: boolean } = {},
): Promise<z.infer<S>> {
  const opts = { ...init, auth: init.auth ?? true };
  let resp = await send(path, opts);
  if (resp.status === 401 && opts.auth && (await refreshSession())) resp = await send(path, opts);
  if (resp.status === 401 && opts.auth) useSession.getState().setPhase("signed_out");
  const data: unknown = resp.status === 204 ? null : await resp.json().catch(() => null);
  if (!resp.ok) {
    const detail = (data as { detail?: { code?: string; message?: string } | unknown[] } | null)?.detail;
    const d = !Array.isArray(detail) ? detail : undefined;
    throw new ApiError(resp.status, d?.code ?? (resp.status === 422 ? "validation" : "http_error"), d?.message ?? `HTTP ${resp.status}`);
  }
  return schema.parse(data) as z.infer<S>;
}

/** A binary download (a ZIP, for example) with the same sign-in handling as ``api``. */
export async function apiBlob(path: string): Promise<Blob> {
  const opts = { auth: true };
  let resp = await send(path, opts);
  if (resp.status === 401 && (await refreshSession())) resp = await send(path, opts);
  if (resp.status === 401) useSession.getState().setPhase("signed_out");
  if (!resp.ok) throw new ApiError(resp.status, "http_error", `HTTP ${resp.status}`);
  return resp.blob();
}

export function wsBase(): string {
  return backendUrl().replace(/^http/, "ws");
}
