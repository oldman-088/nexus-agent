import * as RT from "@radix-ui/react-tabs";
import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export interface TabDef {
  id: string;
  label: ReactNode;
  content: ReactNode;
}

/** Radix tabs: arrow keys move between tabs (mirrored automatically in RTL through `dir`). */
export function Tabs({ tabs, value, onValueChange, label }: { tabs: TabDef[]; value: string; onValueChange(v: string): void; label: string }) {
  return (
    <RT.Root value={value} onValueChange={onValueChange} dir={document.documentElement.dir === "rtl" ? "rtl" : "ltr"}>
      <RT.List aria-label={label} className="mb-4 flex flex-wrap gap-1 border-b border-nx-border">
        {tabs.map((t) => (
          <RT.Trigger
            key={t.id}
            value={t.id}
            className={cn("rounded-t-nx-md px-4 py-2 text-sm text-nx-muted hover:bg-nx-surface-2", "data-[state=active]:border-b-2 data-[state=active]:border-nx-accent data-[state=active]:font-medium data-[state=active]:text-nx-text")}
          >
            {t.label}
          </RT.Trigger>
        ))}
      </RT.List>
      {tabs.map((t) => (
        <RT.Content key={t.id} value={t.id} className="outline-none">
          {t.content}
        </RT.Content>
      ))}
    </RT.Root>
  );
}
