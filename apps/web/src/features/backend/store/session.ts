import { create } from "zustand";
import type { Me } from "../api/schemas";

// Access token: sessionStorage with its expiry (survives a reload within its lifetime).
// Refresh token: localStorage (rotated on every use). The desktop app and the local backend are the only parties involved.
const ACCESS = "nexus.access";
const REFRESH = "nexus.refresh";

export type AuthPhase = "loading" | "needs_setup" | "signed_out" | "signed_in" | "backend_down";

interface SessionState {
  phase: AuthPhase;
  me: Me | null;
  access: string | null;
  setPhase(phase: AuthPhase): void;
  setMe(me: Me | null): void;
  setTokens(pair: { access_token: string; refresh_token: string; expires_in: number } | null): void;
  can(permission: string): boolean;
}

function loadAccess(): string | null {
  try {
    const raw = sessionStorage.getItem(ACCESS);
    if (!raw) return null;
    const { token, exp } = JSON.parse(raw) as { token: string; exp: number };
    return exp > Date.now() + 5000 ? token : null;
  } catch {
    return null;
  }
}

export const useSession = create<SessionState>()((set, get) => ({
  phase: "loading",
  me: null,
  access: loadAccess(),
  setPhase: (phase) => set({ phase }),
  setMe: (me) => set({ me }),
  setTokens: (pair) => {
    if (!pair) {
      sessionStorage.removeItem(ACCESS);
      localStorage.removeItem(REFRESH);
      set({ access: null });
      return;
    }
    sessionStorage.setItem(ACCESS, JSON.stringify({ token: pair.access_token, exp: Date.now() + pair.expires_in * 1000 }));
    localStorage.setItem(REFRESH, pair.refresh_token);
    set({ access: pair.access_token });
  },
  can: (permission) => get().me?.permissions.includes(permission) ?? false,
}));

export const refreshToken = (): string | null => localStorage.getItem(REFRESH);
