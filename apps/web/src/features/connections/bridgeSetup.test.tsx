import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { bridgeFetch } from "@/features/bridge/api/client";
import { useBridgeAuth } from "@/features/bridge/store/bridgeAuth";
import i18n from "@/i18n";
import { z } from "zod";
import { AdaptersCard } from "./components/AdaptersCard";
import { BridgeTokenGate } from "./components/BridgeTokenGate";

const FRESH = "fresh-bridge-token-0123456789abcdefghij";
const FILE = "/home/owner/.nexus-trial/bridge/api-token";

vi.mock("@/features/backend/api/client", () => ({
  api: vi.fn(async () => ({ token: FRESH, token_file: FILE })),
}));
const adapters = { data: undefined, isPending: false, isError: true, refetch: vi.fn() };
vi.mock("@/features/bridge/api/queries", () => ({
  useAdapters: () => adapters,
  useConfirmTerms: () => ({ mutate: vi.fn(), isPending: false }),
}));

function bridgeAccepting(token: string) {
  return vi.fn(async (_url: string, init?: RequestInit) => {
    const ok = (init?.headers as Record<string, string>).Authorization === `Bearer ${token}`;
    return new Response(JSON.stringify(ok ? { ok: true } : { detail: { code: "unauthorized", message: "bad token" } }), { status: ok ? 200 : 401 });
  });
}

describe("connecting the web app to the local bridge", () => {
  beforeEach(async () => {
    await i18n.changeLanguage("en");
    useBridgeAuth.getState().setToken(null);
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("replaces a token left over from another bridge and repeats the request", async () => {
    const fetchMock = bridgeAccepting(FRESH);
    vi.stubGlobal("fetch", fetchMock);
    useBridgeAuth.getState().setToken("stale-token-of-some-other-bridge-000000");
    await expect(bridgeFetch("/v1/adapters", z.object({ ok: z.boolean() }))).resolves.toEqual({ ok: true });
    expect(useBridgeAuth.getState().token).toBe(FRESH);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("does not loop when the backend has nothing better than the refused token", async () => {
    const fetchMock = bridgeAccepting("nobody-has-this-token");
    vi.stubGlobal("fetch", fetchMock);
    useBridgeAuth.getState().setToken(FRESH);
    await expect(bridgeFetch("/v1/adapters", z.object({ ok: z.boolean() }))).rejects.toMatchObject({ status: 401 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("says the adapters could not be read instead of showing an empty list", () => {
    render(<AdaptersCard />);
    expect(screen.getByRole("alert")).toBeTruthy();
  });

  it("names the token file this backend actually reads", async () => {
    render(<BridgeTokenGate />);
    await waitFor(() => expect(screen.getByText(FILE)).toBeTruthy());
    expect(screen.queryByText("~/.nexus/bridge/api-token")).toBeNull();
  });
});
