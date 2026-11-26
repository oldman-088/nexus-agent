import { create } from "zustand";
import { cn } from "@/lib/cn";

interface Toast {
  id: number;
  tone: "info" | "success" | "danger";
  text: string;
}

let next = 1;

export const useToasts = create<{ toasts: Toast[]; push(tone: Toast["tone"], text: string): void; dismiss(id: number): void }>()(
  (set, get) => ({
    toasts: [],
    push: (tone, text) => {
      const id = next++;
      set({ toasts: [...get().toasts, { id, tone, text }] });
      setTimeout(() => get().dismiss(id), 5000);
    },
    dismiss: (id) => set({ toasts: get().toasts.filter((t) => t.id !== id) }),
  }),
);

export function toast(tone: Toast["tone"], text: string): void {
  useToasts.getState().push(tone, text);
}

const TONE: Record<Toast["tone"], string> = {
  info: "border-nx-info bg-nx-info-bg text-nx-info",
  success: "border-nx-success bg-nx-success-bg text-nx-success",
  danger: "border-nx-danger bg-nx-danger-bg text-nx-danger",
};

/** aria-live region: screen readers announce every toast. */
export function Toaster() {
  const toasts = useToasts((s) => s.toasts);
  return (
    <div aria-live="polite" aria-atomic="false" className="pointer-events-none fixed bottom-4 end-4 z-[60] flex max-w-sm flex-col gap-2">
      {toasts.map((t) => (
        <div key={t.id} role="status" className={cn("pointer-events-auto rounded-nx-md border px-4 py-3 text-sm shadow-nx-md", TONE[t.tone])}>
          {t.text}
        </div>
      ))}
    </div>
  );
}
