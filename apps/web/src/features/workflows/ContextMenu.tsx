import { useEffect, useRef } from "react";

export interface MenuItem {
  id: string;
  label: string;
  run(): void;
  disabled?: boolean;
}

/** Right-click menu: focus moves into it, arrows move, Escape and outside clicks close it. */
export function ContextMenu({ at, items, onClose, label }: { at: { x: number; y: number }; items: MenuItem[]; onClose(): void; label: string }) {
  const ref = useRef<HTMLUListElement>(null);
  useEffect(() => {
    ref.current?.querySelector<HTMLButtonElement>("button:not(:disabled)")?.focus();
    const outside = (e: PointerEvent): void => {
      if (!ref.current?.contains(e.target as globalThis.Node)) onClose();
    };
    document.addEventListener("pointerdown", outside, true);
    return () => document.removeEventListener("pointerdown", outside, true);
  }, [onClose]);
  const move = (step: number): void => {
    const buttons = [...(ref.current?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])];
    const i = buttons.indexOf(document.activeElement as HTMLButtonElement);
    buttons[(i + step + buttons.length) % buttons.length]?.focus();
  };
  return (
    <ul
      ref={ref}
      role="menu"
      aria-label={label}
      data-testid="context-menu"
      className="fixed z-40 min-w-44 rounded-nx-md border border-nx-border bg-nx-surface p-1 shadow-nx-md"
      // physical coordinates from the pointer event
      style={{ top: Math.min(at.y, window.innerHeight - 40 * items.length), ["left" as string]: Math.min(at.x, window.innerWidth - 190) }}
      onKeyDown={(e) => {
        if (e.key === "Escape") onClose();
        else if (e.key === "ArrowDown") move(1);
        else if (e.key === "ArrowUp") move(-1);
        else return;
        e.preventDefault();
        e.stopPropagation();
      }}
    >
      {items.map((item) => (
        <li key={item.id} role="none">
          <button
            type="button"
            role="menuitem"
            disabled={item.disabled}
            data-testid={`menu-${item.id}`}
            className="w-full rounded-nx-sm px-3 py-1.5 text-start text-sm hover:bg-nx-surface-2 disabled:opacity-50"
            onClick={() => {
              item.run();
              onClose();
            }}
          >
            {item.label}
          </button>
        </li>
      ))}
    </ul>
  );
}
