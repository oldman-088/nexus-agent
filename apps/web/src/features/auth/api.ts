import { z } from "zod";
import { api, ApiError, refreshSession } from "../backend/api/client";
import { MeSchema, TokenPairSchema } from "../backend/api/schemas";
import { refreshToken, useSession } from "../backend/store/session";

const StatusSchema = z.object({ needs_setup: z.boolean() });

/** Decide what to show first: the app, the login form, the first-run setup, or "backend not running". */
export async function bootSession(): Promise<void> {
  const { setPhase, setMe, access } = useSession.getState();
  try {
    if (!access && refreshToken()) await refreshSession();
    if (useSession.getState().access) {
      setMe(await api("/auth/me", MeSchema));
      setPhase("signed_in");
      return;
    }
    const { needs_setup } = await api("/auth/status", StatusSchema, { auth: false });
    setPhase(needs_setup ? "needs_setup" : "signed_out");
  } catch (err) {
    setPhase(err instanceof ApiError && err.code === "offline" ? "backend_down" : "signed_out");
  }
}

async function finish(pair: z.infer<typeof TokenPairSchema>): Promise<void> {
  useSession.getState().setTokens(pair);
  useSession.getState().setMe(await api("/auth/me", MeSchema));
  useSession.getState().setPhase("signed_in");
}

export async function login(email: string, password: string): Promise<void> {
  await finish(await api("/auth/login", TokenPairSchema, { method: "POST", body: { email, password }, auth: false }));
}

export async function setupOwner(body: { email: string; password: string; display_name: string; organization_name: string }): Promise<void> {
  await finish(await api("/auth/setup", TokenPairSchema, { method: "POST", body, auth: false }));
}

export async function logout(): Promise<void> {
  try {
    await api("/auth/logout", z.object({ ok: z.boolean() }), { method: "POST" });
  } finally {
    useSession.getState().setTokens(null);
    useSession.getState().setMe(null);
    useSession.getState().setPhase("signed_out");
  }
}
