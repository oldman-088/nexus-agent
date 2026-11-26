import { useEffect } from "react";
import i18n, { LANGUAGES } from "@/i18n";
import { usePreferences } from "@/stores/preferences";

/** Keeps <html lang dir data-theme> in sync with the owner's preferences. */
export function useDocumentLocale(): void {
  const language = usePreferences((s) => s.language);
  const theme = usePreferences((s) => s.theme);
  useEffect(() => {
    void i18n.changeLanguage(language);
    const dir = LANGUAGES.find((l) => l.code === language)?.dir ?? "rtl";
    document.documentElement.lang = language;
    document.documentElement.dir = dir;
  }, [language]);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
}
