import type { KeyboardEvent, MouseEvent, RefObject, WheelEvent } from "react";
import { useRef } from "react";
import { useTranslation } from "react-i18next";
import type { LiveInput } from "../hooks/useLiveView";

const BUTTONS = ["left", "middle", "right"] as const;

/**
 * The live picture of the tab. Owner input (mouse, wheel, keys, paste) is relayed to the real page.
 * NEXUS itself never clicks or types here: everything is the owner's own action.
 */
export function LiveScreen({
  imgRef,
  send,
  toPage,
}: {
  imgRef: RefObject<HTMLImageElement | null>;
  send(input: LiveInput): void;
  toPage(x: number, y: number): { x: number; y: number } | null;
}) {
  const { t } = useTranslation();
  const lastMove = useRef(0);

  const mouse = (action: "move" | "down" | "up") => (e: MouseEvent<HTMLImageElement>) => {
    if (action === "move") {
      const now = performance.now();
      if (now - lastMove.current < 50) return;
      lastMove.current = now;
    } else {
      e.preventDefault();
      e.currentTarget.parentElement?.focus();
    }
    const p = toPage(e.clientX, e.clientY);
    if (!p) return;
    send({ type: "mouse", action, ...p, button: action === "move" ? "none" : (BUTTONS[e.button] ?? "left"), click_count: 1 });
  };

  const wheel = (e: WheelEvent<HTMLImageElement>) => {
    const p = toPage(e.clientX, e.clientY);
    if (p) send({ type: "mouse", action: "wheel", ...p, delta_x: e.deltaX, delta_y: e.deltaY });
  };

  const key = (action: "down" | "up") => (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape" || e.key === "Tab") return; // keep dialog/keyboard navigation working
    e.preventDefault();
    const printable = e.key.length === 1 && !e.ctrlKey && !e.metaKey;
    send({ type: "key", action, key: e.key, code: e.code, ...(printable && action === "down" ? { text: e.key } : {}) });
  };

  return (
    <div
      tabIndex={0}
      role="application"
      aria-label={t("live.screenLabel")}
      aria-roledescription={t("live.screenRole")}
      onKeyDown={key("down")}
      onKeyUp={key("up")}
      onPaste={(e) => {
        const text = e.clipboardData.getData("text/plain");
        if (text) {
          e.preventDefault();
          send({ type: "text", text: text.slice(0, 2000) });
        }
      }}
      className="relative overflow-hidden rounded-nx-md border border-nx-border bg-nx-surface-2"
      data-testid="live-screen"
    >
      <img
        ref={imgRef}
        alt={t("live.screenAlt")}
        draggable={false}
        onMouseDown={mouse("down")}
        onMouseUp={mouse("up")}
        onMouseMove={mouse("move")}
        onWheel={wheel}
        onContextMenu={(e) => e.preventDefault()}
        className="block h-auto w-full cursor-crosshair select-none"
      />
    </div>
  );
}
