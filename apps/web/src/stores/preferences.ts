import { create } from "zustand";
import { persist } from "zustand/middleware";

export type Language = "ar" | "en" | "fa";
export type Theme = "dark" | "light";

interface PreferencesState {
  language: Language;
  theme: Theme;
  setLanguage(language: Language): void;
  setTheme(theme: Theme): void;
  toggleTheme(): void;
}

export const RTL_LANGUAGES: ReadonlySet<Language> = new Set(["ar", "fa"]);

export const usePreferences = create<PreferencesState>()(
  persist(
    (set, get) => ({
      language: "ar",
      theme: "dark",
      setLanguage: (language) => set({ language }),
      setTheme: (theme) => set({ theme }),
      toggleTheme: () => set({ theme: get().theme === "dark" ? "light" : "dark" }),
    }),
    { name: "nexus.preferences" },
  ),
);
