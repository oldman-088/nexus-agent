import { create } from "zustand";

export type UiMode = "simple" | "advanced";

const KEY = "nexus.ui-mode";

function read(): UiMode {
  try {
    return localStorage.getItem(KEY) === "advanced" ? "advanced" : "simple";
  } catch {
    return "simple";
  }
}

/** Simple (beginners: few fields, plain words) or advanced (everything). Remembered in this browser only. */
export const useUiMode = create<{ mode: UiMode; setMode(mode: UiMode): void }>((set) => ({
  mode: read(),
  setMode: (mode) => {
    try {
      localStorage.setItem(KEY, mode);
    } catch {
      /* private window: the choice just lasts for this visit */
    }
    set({ mode });
  },
}));
