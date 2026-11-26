import { create } from "zustand";

export const WIZARD_STEPS = ["tampermonkey", "userscript", "bridge", "provider", "pair", "tab", "selectors", "prompt", "save"] as const;
export type WizardStep = (typeof WIZARD_STEPS)[number];

interface WizardState {
  open: boolean;
  step: number;
  adapterId: string;
  tabId: string | null;
  selectorPassed: boolean;
  promptPassed: boolean;
  start(): void;
  close(): void;
  go(step: number): void;
  patch(p: Partial<Pick<WizardState, "adapterId" | "tabId" | "selectorPassed" | "promptPassed">>): void;
}

export const useWizard = create<WizardState>()((set) => ({
  open: false,
  step: 0,
  adapterId: "mock",
  tabId: null,
  selectorPassed: false,
  promptPassed: false,
  start: () => set({ open: true, step: 0, tabId: null, selectorPassed: false, promptPassed: false }),
  close: () => set({ open: false }),
  go: (step) => set({ step: Math.max(0, Math.min(WIZARD_STEPS.length - 1, step)) }),
  patch: (p) => set(p),
}));
