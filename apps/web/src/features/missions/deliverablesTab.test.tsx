import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import i18n from "@/i18n";
import { DeliverableFileSchema, DeliverableFilesSchema, DeliverablesView, type DeliverableFile, type DeliverableFiles } from "./DeliverablesTab";

const data: DeliverableFiles = {
  mission_id: "msn_1",
  ref: "main",
  commit: "abc",
  merged_changes: 3,
  files: [
    { path: "README.md", size: 40 },
    { path: "src/core.py", size: 2048 },
  ],
};
const file: DeliverableFile = { path: "src/core.py", size: 2048, text: true, too_large: false, content: "def run():\n    return 1\n" };

function show(over: Partial<Parameters<typeof DeliverablesView>[0]> = {}) {
  const props = { data, selected: null, file: null, onSelect: vi.fn(), onDownload: vi.fn(), ...over };
  render(<DeliverablesView {...props} />);
  return props;
}

describe("the deliverables tab of a mission", () => {
  afterEach(cleanup);
  beforeEach(async () => {
    await i18n.changeLanguage("en");
  });

  it("lists the merged files and says unmerged work is not shown", () => {
    show();
    expect(screen.getByText("README.md")).toBeTruthy();
    expect(screen.getByText("src/core.py")).toBeTruthy();
    expect(screen.getByText(/after 3 merged changes\. Unmerged work is not shown/)).toBeTruthy();
    expect(screen.queryByTestId("deliverables-nothing-merged")).toBeNull();
  });

  it("opens a file and shows its contents", () => {
    const props = show();
    fireEvent.click(screen.getByText("src/core.py"));
    expect(props.onSelect).toHaveBeenCalledWith("src/core.py");
    cleanup();
    show({ selected: "src/core.py", file });
    expect(screen.getByTestId("deliverable-content").textContent).toContain("def run():");
  });

  it("downloads the ZIP, and cannot when there are no files", () => {
    const props = show();
    fireEvent.click(screen.getByTestId("deliverables-download"));
    expect(props.onDownload).toHaveBeenCalledOnce();
    cleanup();
    show({ data: { ...data, merged_changes: 0, files: [] } });
    expect((screen.getByTestId("deliverables-download") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId("deliverables-nothing-merged")).toBeTruthy();
  });

  it("does not dump a file that is not text or too large", () => {
    show({ selected: "a.bin", file: { path: "a.bin", size: 4, text: false, too_large: false, content: null } });
    expect(screen.queryByTestId("deliverable-content")).toBeNull();
    expect(screen.getByText(/not text/)).toBeTruthy();
    cleanup();
    show({ selected: "big", file: { path: "big", size: 9e6, text: false, too_large: true, content: null } });
    expect(screen.getByText(/too large/)).toBeTruthy();
  });

  it("reports a failed download", () => {
    show({ failed: true });
    expect(screen.getByRole("alert").textContent).toContain("download failed");
  });

  it("is translated into Arabic and Persian", async () => {
    await i18n.changeLanguage("ar");
    show();
    expect(screen.getByText("النتيجة النهائية")).toBeTruthy();
    expect(screen.getByText("تنزيل ZIP")).toBeTruthy();
    cleanup();
    await i18n.changeLanguage("fa");
    show();
    expect(screen.getByText("نتیجهٔ نهایی")).toBeTruthy();
  });

  it("parses the backend's answers", () => {
    expect(DeliverableFilesSchema.parse(data)).toEqual(data);
    expect(DeliverableFileSchema.parse(file)).toEqual(file);
  });

  it("offers the execution report beside the files", () => {
    const onReport = vi.fn();
    show({ onReport });
    fireEvent.click(screen.getByTestId("deliverables-report"));
    expect(onReport).toHaveBeenCalledOnce();
  });
});
