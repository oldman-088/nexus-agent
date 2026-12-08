import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "@/i18n";

const sent = vi.hoisted(() => ({ calls: [] as { path: string; body: Record<string, unknown> }[] }));
vi.mock("@/features/backend/api/client", async (orig) => ({
  ...(await orig<typeof import("@/features/backend/api/client")>()),
  api: vi.fn(async (path: string, _schema: unknown, init: { body: Record<string, unknown> }) => {
    sent.calls.push({ path, body: init.body });
    return { id: "x", key: "k", kind: "tool_call", target: "t", agent_id: null, run_id: null, mission_id: null, task_id: null, status: "succeeded", idempotency: "none", attempts: 1, settled: false, resolved_by: "u", created_at: 1, updated_at: 2 };
  }),
}));

import { type Operation, ResolveDialog } from "./OperationsPage";

const op = (kind: string): Operation => ({
  id: "op1", key: "model:m:p", kind, target: "c", agent_id: null, run_id: null, mission_id: null, task_id: null,
  status: "unknown", idempotency: "none", attempts: 2, settled: false, error: null, history: [], resolved_by: null,
  epoch: null, transport_keys: [], result_recorded: false, created_at: 1, updated_at: 2,
});

function open(o: Operation) {
  render(
    <QueryClientProvider client={new QueryClient()}>
      <ResolveDialog op={o} onClose={() => undefined} />
    </QueryClientProvider>,
  );
}

describe("the owner's resolution dialog", () => {
  afterEach(cleanup);
  beforeEach(async () => {
    await i18n.changeLanguage("en");
    sent.calls = [];
  });

  it("warns about duplicate effects and never offers a silent one-click replay", () => {
    open(op("tool_call"));
    expect(screen.getByText(/duplicate its effect/i)).toBeTruthy();
    expect((screen.getByTestId("resolve-submit") as HTMLButtonElement).disabled).toBe(true); // a risky action needs a note
    fireEvent.click(screen.getByLabelText(/I do not know/i));
    fireEvent.change(screen.getByTestId("resolve-note"), { target: { value: "x".repeat(40) } });
    expect((screen.getByTestId("resolve-submit") as HTMLButtonElement).disabled).toBe(true); // note alone is not enough
    fireEvent.click(screen.getByTestId("confirm-replay"));
    expect((screen.getByTestId("resolve-submit") as HTMLButtonElement).disabled).toBe(false);
  });

  it("sends a confirmed success as a success: no replay flag, and no invented answer", async () => {
    open(op("model_call"));
    fireEvent.change(screen.getByTestId("resolve-note"), { target: { value: "the provider shows the message was delivered" } });
    fireEvent.click(screen.getByTestId("resolve-submit"));
    await waitFor(() => expect(sent.calls).toHaveLength(1));
    expect(sent.calls[0]?.path).toBe("/external-operations/op1/resolve");
    expect(sent.calls[0]?.body).toEqual({ outcome: "succeeded", note: "the provider shows the message was delivered", confirm_replay: false });
  });

  it("sends a replay only with the explicit confirmation", async () => {
    open(op("tool_call"));
    fireEvent.click(screen.getByLabelText(/I do not know/i));
    fireEvent.change(screen.getByTestId("resolve-note"), { target: { value: "could not tell if it ran; I accept a duplicate" } });
    fireEvent.click(screen.getByTestId("confirm-replay"));
    fireEvent.click(screen.getByTestId("resolve-submit"));
    await waitFor(() => expect(sent.calls).toHaveLength(1));
    expect(sent.calls[0]?.body.outcome).toBe("replay");
    expect(sent.calls[0]?.body.confirm_replay).toBe(true);
  });
});
