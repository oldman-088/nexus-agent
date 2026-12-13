import type { z } from "zod";
import { replaceRefusedBridgeToken, useBridgeAuth } from "../store/bridgeAuth";

export class BridgeError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details?: unknown,
  ) {
    super(message);
    this.name = "BridgeError";
  }
}

/** Calls the local bridge API with the API token and validates the response shape. */
export async function bridgeFetch<S extends z.ZodTypeAny>(
  path: string,
  schema: S,
  init: { method?: string; body?: unknown; signal?: AbortSignal } = {},
): Promise<z.infer<S>> {
  const { url, token } = useBridgeAuth.getState();
  if (!token) throw new BridgeError(401, "no_token", "No bridge token");
  const send = async (bearer: string): Promise<Response> => {
    try {
      return await fetch(url + path, {
        method: init.method ?? "GET",
        headers: { Authorization: `Bearer ${bearer}`, ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}) },
        body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
        signal: init.signal,
      });
    } catch {
      throw new BridgeError(0, "offline", "The bridge is not reachable");
    }
  };
  let resp = await send(token);
  // a refused request changed nothing, so it is safe to repeat once with the right token
  if (resp.status === 401 && (await replaceRefusedBridgeToken(token))) resp = await send(useBridgeAuth.getState().token ?? token);
  const data: unknown = await resp.json().catch(() => null);
  if (!resp.ok) {
    const detail = (data as { detail?: { code?: string; message?: string; errors?: unknown } } | null)?.detail;
    throw new BridgeError(resp.status, detail?.code ?? "http_error", detail?.message ?? `HTTP ${resp.status}`, detail?.errors);
  }
  return schema.parse(data) as z.infer<S>;
}

/** Unauthenticated health probe (used by the wizard before a token exists). */
export async function bridgeHealth(url = useBridgeAuth.getState().url): Promise<boolean> {
  try {
    const resp = await fetch(`${url}/health`);
    return resp.ok;
  } catch {
    return false;
  }
}

export function wsUrl(path: string): string {
  return useBridgeAuth.getState().url.replace(/^http/, "ws") + path;
}
