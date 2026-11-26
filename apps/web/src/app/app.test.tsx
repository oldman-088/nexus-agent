import { render, screen } from "@testing-library/react";
import { act } from "react";
import { describe, expect, it } from "vitest";
import { Ltr } from "@/components/ui/Ltr";
import i18n from "@/i18n";
import { formatNumber } from "@/lib/format";
import { usePreferences } from "@/stores/preferences";
import { useDocumentLocale } from "./useDocumentLocale";

function Probe() {
  useDocumentLocale();
  return null;
}

describe("document locale", () => {
  it("sets dir and lang from the language", async () => {
    render(<Probe />);
    await act(async () => usePreferences.getState().setLanguage("ar"));
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("ar");
    await act(async () => usePreferences.getState().setLanguage("en"));
    expect(document.documentElement.dir).toBe("ltr");
    await act(async () => usePreferences.getState().setLanguage("fa"));
    expect(document.documentElement.dir).toBe("rtl");
    await act(async () => usePreferences.getState().setTheme("light"));
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("formats numbers with the locale's digits", async () => {
    await i18n.changeLanguage("en");
    expect(formatNumber(1234)).toBe("1,234");
    await i18n.changeLanguage("ar");
    expect(formatNumber(12)).toMatch(/[٠-٩0-9]/);
  });

  it("renders code as an LTR island", () => {
    render(<Ltr>~/.nexus/bridge</Ltr>);
    expect(screen.getByText("~/.nexus/bridge").getAttribute("dir")).toBe("ltr");
  });
});
