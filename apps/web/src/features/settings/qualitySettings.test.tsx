import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "@/i18n";
import { QualitySettings } from "./QualitySettings";

const mutate = vi.fn();
const saved = { required_checks: ["python -m unittest"], check_merge_result: false, fake_secrets: [] };
vi.mock("../backend/api/queries", () => ({
  useQualitySettings: () => ({ data: saved }),
  useSaveQualitySettings: () => ({ mutate, isPending: false }),
}));
vi.mock("../backend/store/session", () => ({ useSession: () => true }));

describe("project quality settings", () => {
  beforeEach(async () => {
    mutate.mockReset();
    await i18n.changeLanguage("en");
  });
  afterEach(cleanup);

  it("shows what is saved and sends the whole form, one item per line", () => {
    render(<QualitySettings />);
    expect((screen.getByTestId("quality-checks") as HTMLTextAreaElement).value).toBe("python -m unittest");
    fireEvent.change(screen.getByTestId("quality-checks"), { target: { value: "python -m unittest\n\n python check.py " } });
    fireEvent.click(screen.getByTestId("quality-merged"));
    fireEvent.click(screen.getByTestId("quality-save"));
    expect(mutate.mock.calls[0]![0]).toEqual({
      required_checks: ["python -m unittest", "python check.py"],
      check_merge_result: true,
      fake_secrets: [],
    });
  });
});
