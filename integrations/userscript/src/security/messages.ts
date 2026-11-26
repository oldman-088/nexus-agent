import type { Adapter, InboundMessage } from "../types";
import { validateAdapter, validateInbound } from "./generated/validators";

/** Parses and schema-validates a bridge message. Anything unexpected is dropped (returns null). */
export function parseInbound(raw: unknown): InboundMessage | null {
  if (typeof raw !== "string" || raw.length > 400_000) return null;
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  return validateInbound(data) ? (data as InboundMessage) : null;
}

export function adapterErrors(data: unknown): string[] {
  if (validateAdapter(data)) return [];
  return (validateAdapter.errors ?? []).map((e) => `${e.instancePath || "/"} ${e.message ?? "invalid"}`);
}

export function isAdapter(data: unknown): data is Adapter {
  return adapterErrors(data).length === 0;
}
