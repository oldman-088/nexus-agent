import { create } from "zustand";

// The bridge API token. In the desktop app it comes from the Electron preload (read from the bridge's
// 0600 token file). In a normal browser the owner pastes it once; it is kept in sessionStorage only.

interface DesktopBridge {
  url: string;
  token: string | null;
}

declare global {
  interface Window {
    nexusDesktop?: { bridge?: DesktopBridge; backend?: { url: string }; getHealth?: () => Promise<unknown>; getBackendHealth?: () => Promise<unknown> };
  }
}

const TOKEN_KEY = "nexus.bridgeToken";
const URL_KEY = "nexus.bridgeUrl";
export const DEFAULT_BRIDGE_URL = "http://127.0.0.1:4317";

function initialUrl(): string {
  return window.nexusDesktop?.bridge?.url ?? localStorage.getItem(URL_KEY) ?? DEFAULT_BRIDGE_URL;
}

function initialToken(): string | null {
  return window.nexusDesktop?.bridge?.token ?? sessionStorage.getItem(TOKEN_KEY);
}

interface BridgeAuthState {
  url: string;
  token: string | null;
  fromDesktop: boolean;
  setToken(token: string | null): void;
  setUrl(url: string): void;
}

export const useBridgeAuth = create<BridgeAuthState>()((set) => ({
  url: initialUrl(),
  token: initialToken(),
  fromDesktop: Boolean(window.nexusDesktop?.bridge?.token),
  setToken: (token) => {
    if (token) sessionStorage.setItem(TOKEN_KEY, token);
    else sessionStorage.removeItem(TOKEN_KEY);
    set({ token });
  },
  setUrl: (url) => {
    const clean = url.replace(/\/+$/, "");
    localStorage.setItem(URL_KEY, clean);
    set({ url: clean });
  },
}));

export function isLoopbackUrl(url: string): boolean {
  try {
    const u = new URL(url);
    return u.protocol === "http:" && (u.hostname === "127.0.0.1" || u.hostname === "localhost");
  } catch {
    return false;
  }
}

/** The bridge token this backend reads and the file it is in (signed-in owner only), or null. */
export async function fetchBridgeSetup(): Promise<{ token: string | null; token_file?: string } | null> {
  try {
    const { api } = await import("@/features/backend/api/client");
    const { z } = await import("zod");
    return await api("/connections/bridge/token", z.object({ token: z.string().nullable(), token_file: z.string().optional() }));
  } catch {
    return null; // not signed in or not allowed: the manual field stays available
  }
}

/** With no token yet, asks the backend for the local bridge token and keeps it for this tab. */
export async function autoLoadBridgeToken(): Promise<void> {
  if (useBridgeAuth.getState().token) return;
  const res = await fetchBridgeSetup();
  if (res?.token && !useBridgeAuth.getState().token) useBridgeAuth.getState().setToken(res.token);
}

/** The bridge refused ``refused`` (kept in this tab from another bridge folder, say). True when a different token is
 *  now in place, so the request is worth repeating once. */
export async function replaceRefusedBridgeToken(refused: string): Promise<boolean> {
  if (useBridgeAuth.getState().fromDesktop) return false;
  const current = useBridgeAuth.getState().token;
  if (current && current !== refused) return true; // another request already replaced it
  const res = await fetchBridgeSetup();
  if (!res?.token || res.token === refused) return false;
  useBridgeAuth.getState().setToken(res.token);
  return true;
}
