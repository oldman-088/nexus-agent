import { useTranslation } from "react-i18next";
import { cn } from "@/lib/cn";
import { type UiMode, useUiMode } from "./uiMode";

const MODES: UiMode[] = ["simple", "advanced"];

/** Switch between the simple and the advanced view of a form. The same choice applies to agents and teams. */
export function ModeToggle() {
  const { t } = useTranslation();
  const { mode, setMode } = useUiMode();
  return (
    <div className="flex flex-wrap items-center gap-3">
      <div role="radiogroup" aria-label={t("mode.label")} className="inline-flex rounded-nx-md border border-nx-border bg-nx-surface-2 p-0.5">
        {MODES.map((m) => (
          <button
            key={m}
            type="button"
            role="radio"
            aria-checked={mode === m}
            data-testid={`ui-mode-${m}`}
            onClick={() => setMode(m)}
            className={cn("h-8 rounded-nx-sm px-3 text-sm", mode === m ? "bg-nx-accent text-nx-on-accent" : "text-nx-muted hover:text-nx-text")}
          >
            {t(`mode.${m}`)}
          </button>
        ))}
      </div>
      <p className="text-xs text-nx-muted">{t(`mode.${mode}Help`)}</p>
    </div>
  );
}
