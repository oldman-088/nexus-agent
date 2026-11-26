import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

/** LTR island for code, URLs, paths, ids, model names and selectors inside RTL text. */
export function Ltr({ children, className, mono = true }: { children: ReactNode; className?: string; mono?: boolean }) {
  return (
    <bdi dir="ltr" className={cn(mono && "font-mono text-xs", "break-all", className)}>
      {children}
    </bdi>
  );
}
