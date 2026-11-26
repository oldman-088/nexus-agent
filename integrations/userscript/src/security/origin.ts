import type { Adapter } from "../types";

/** The userscript only ever talks to a bridge on this machine. */
export function isLoopbackBridge(url: string): boolean {
  try {
    const parsed = new URL(url);
    return (parsed.protocol === "ws:" || parsed.protocol === "wss:") && (parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost");
  } catch {
    return false;
  }
}

/** Defense in depth: act only on pages whose origin the active adapter lists (the bridge checks this too). */
export function originAllowed(adapter: Adapter, origin: string): boolean {
  return adapter.enabled && adapter.origins.includes(origin);
}

export function healthUrl(bridgeWsUrl: string): string {
  const parsed = new URL(bridgeWsUrl);
  return `http://${parsed.host}/health`;
}
