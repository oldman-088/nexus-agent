import { useTranslation } from "react-i18next";
import { DRAG_TYPE } from "./Canvas";
import { NODE_TYPES } from "./model";

const CATEGORIES = ["flow", "ai", "action", "logic", "human"];

/** Component library: drag a node onto the canvas, or activate it to add it (keyboard friendly). */
export function Palette({ onAdd, disabled }: { onAdd(type: string): void; disabled: boolean }) {
  const { t } = useTranslation();
  return (
    <nav aria-label={t("studio.palette")} className="flex flex-col gap-3 overflow-auto p-3">
      {CATEGORIES.map((c) => (
        <section key={c}>
          <h2 className="mb-1 text-xs font-semibold text-nx-muted">{t(`studio.category.${c}`)}</h2>
          <ul className="flex flex-wrap gap-1 lg:flex-col">
            {Object.entries(NODE_TYPES)
              .filter(([type, spec]) => spec.category === c && type !== "start")
              .map(([type]) => (
                <li key={type}>
                  <button
                    type="button"
                    draggable={!disabled}
                    disabled={disabled}
                    onDragStart={(e) => e.dataTransfer.setData(DRAG_TYPE, type)}
                    onClick={() => onAdd(type)}
                    data-testid={`add-${type}`}
                    className="w-full rounded-nx-md border border-nx-border bg-nx-surface-2 px-2 py-1.5 text-start text-sm hover:bg-nx-surface-3 disabled:opacity-50"
                  >
                    {t(`studio.node.${type}`)}
                  </button>
                </li>
              ))}
          </ul>
        </section>
      ))}
    </nav>
  );
}
