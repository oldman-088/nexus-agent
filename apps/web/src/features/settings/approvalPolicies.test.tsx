import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "@/i18n";

const state = vi.hoisted(() => ({
  data: null as unknown,
  save: vi.fn(),
  can: true,
}));
vi.mock("../backend/api/queries", async (orig) => ({
  ...(await orig<typeof import("../backend/api/queries")>()),
  useApprovalPolicies: () => ({ data: state.data }),
  useSetApprovalPolicy: () => ({ mutate: state.save, isPending: false }),
}));
vi.mock("../backend/store/session", () => ({ useSession: (sel: (s: { can: () => boolean }) => unknown) => sel({ can: () => state.can }) }));

import { ApprovalPolicies } from "./ApprovalPolicies";

const payload = (merge: string) => ({
  policies: { plan: "human", merge_main: merge, tools_low_risk: "human", tools_high_risk: "human" },
  allowed: { plan: ["auto", "human", "disabled"], merge_main: ["auto", "human", "disabled"], tools_low_risk: ["auto", "human", "disabled"], tools_high_risk: ["human", "disabled"] },
  defaults: { plan: "human", merge_main: "human", tools_low_risk: "human", tools_high_risk: "human" },
});

describe("ApprovalPolicies", () => {
  afterEach(cleanup);
  beforeEach(async () => {
    await i18n.changeLanguage("en");
    state.save.mockReset();
    state.can = true;
  });

  it("shows what the backend stored: human by default, and never offers automatic for high-risk tools", () => {
    state.data = payload("human");
    render(<ApprovalPolicies />);
    expect((screen.getByTestId("policy-merge_main") as HTMLSelectElement).value).toBe("human");
    expect([...(screen.getByTestId("policy-merge_main") as HTMLSelectElement).options].map((o) => o.value)).toEqual(["auto", "human", "disabled"]);
    expect([...(screen.getByTestId("policy-tools_high_risk") as HTMLSelectElement).options].map((o) => o.value)).toEqual(["human", "disabled"]);
    expect(screen.queryByTestId("auto-merge-warning")).toBeNull();
  });

  it("sends exactly the changed category, and warns while automatic merging is on", () => {
    state.data = payload("human");
    const { rerender } = render(<ApprovalPolicies />);
    fireEvent.change(screen.getByTestId("policy-merge_main"), { target: { value: "disabled" } });
    expect(state.save.mock.calls[0]?.[0]).toEqual({ category: "merge_main", value: "disabled" });
    state.data = payload("auto");
    rerender(<ApprovalPolicies />);
    expect((screen.getByTestId("policy-merge_main") as HTMLSelectElement).value).toBe("auto");
    expect(screen.getByTestId("auto-merge-warning")).toBeTruthy();
  });

  it("is read-only without the settings permission", () => {
    state.data = payload("human");
    state.can = false;
    render(<ApprovalPolicies />);
    expect((screen.getByTestId("policy-merge_main") as HTMLSelectElement).disabled).toBe(true);
  });
});
