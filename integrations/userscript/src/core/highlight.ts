import type { Adapter } from "../types";
import { isVisible, queryAll } from "./dom";
import { overlayRoot } from "./panel";

/** Draws labelled boxes over every element an adapter selector matches, for a few seconds (selector test). */
export function highlightSelectors(adapter: Adapter, durationMs = 4000): void {
  const root = overlayRoot();
  const layer = document.createElement("div");
  layer.setAttribute("data-nexus-highlight", "");
  for (const [name, selector] of Object.entries(adapter.selectors)) {
    if (!selector || name === "agent_marker") continue;
    for (const el of queryAll(selector).filter(isVisible)) {
      const rect = el.getBoundingClientRect();
      const box = document.createElement("div");
      box.className = "hl";
      box.style.cssText = `top:${rect.top}px;left:${rect.left}px;width:${rect.width}px;height:${rect.height}px`;
      const tag = document.createElement("span");
      tag.textContent = name;
      box.appendChild(tag);
      layer.appendChild(box);
    }
  }
  root.appendChild(layer);
  setTimeout(() => layer.remove(), durationMs);
}
