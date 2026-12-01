import type { ReactNode } from "react";

/** Title, explanation and actions at the top of a screen. */
export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold">{title}</h1>
        {subtitle ? <p className="mt-1 text-sm text-nx-muted">{subtitle}</p> : null}
      </div>
      {actions}
    </header>
  );
}
