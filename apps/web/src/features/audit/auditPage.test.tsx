import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "@/i18n";
import { AuditPage } from "./AuditPage";

const fetchNextPage = vi.fn();
let hasNextPage = true;
const entry = { id: "a1", action: "agent.update", target_type: "agent", target_id: "x", actor_user_id: "u", actor_agent_id: null, details: {}, created_at: 1 };
vi.mock("../backend/api/queries", () => ({
  useAudit: () => ({ data: { pages: [{ entries: [entry], next: null }] }, hasNextPage, fetchNextPage, isFetchingNextPage: false, isPending: false, isError: false }),
}));
vi.mock("../backend/store/session", () => ({ useSession: () => true }));

describe("the audit log", () => {
  beforeEach(async () => {
    hasNextPage = true;
    fetchNextPage.mockReset();
    await i18n.changeLanguage("en");
  });
  afterEach(cleanup);

  it("says that older entries exist and loads them", () => {
    render(<AuditPage />);
    expect(screen.getByTestId("audit-more").textContent).toContain("Older entries exist");
    fireEvent.click(screen.getByTestId("audit-load-more"));
    expect(fetchNextPage).toHaveBeenCalled();
  });

  it("says when everything is shown", () => {
    hasNextPage = false;
    render(<AuditPage />);
    expect(screen.getByTestId("audit-more").textContent).toContain("All 1 entries");
    expect(screen.queryByTestId("audit-load-more")).toBeNull();
  });
});
