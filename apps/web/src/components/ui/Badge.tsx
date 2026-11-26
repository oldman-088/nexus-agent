import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export type Tone = "neutral" | "success" | "warning" | "danger" | "info" | "accent";

const TONES: Record<Tone, string> = {
  neutral: "bg-nx-surface-3 text-nx-text",
  success: "bg-nx-success-bg text-nx-success",
  warning: "bg-nx-warning-bg text-nx-warning",
  danger: "bg-nx-danger-bg text-nx-danger",
  info: "bg-nx-info-bg text-nx-info",
  accent: "bg-nx-accent text-nx-on-accent",
};

export function Badge({ tone = "neutral", children, className }: { tone?: Tone; children: ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-nx-sm px-2 py-0.5 text-xs font-medium whitespace-nowrap", TONES[tone], className)}>
      {children}
    </span>
  );
}
