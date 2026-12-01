import { useCallback, useReducer } from "react";
import type { Definition } from "./model";

const LIMIT = 100;

export interface History {
  past: Definition[];
  present: Definition;
  future: Definition[];
  group: string | null; // consecutive edits with the same group (typing in one field, one drag) are one undo step
}

export type Action =
  | { type: "set"; next: Definition; group?: string }
  | { type: "end-group" }
  | { type: "undo" }
  | { type: "redo" }
  | { type: "reset"; next: Definition };

export const initial = (present: Definition): History => ({ past: [], present, future: [], group: null });

export function reduce(h: History, a: Action): History {
  switch (a.type) {
    case "set": {
      if (a.next === h.present) return h;
      if (a.group && a.group === h.group) return { ...h, present: a.next, future: [] };
      return { past: [...h.past.slice(-LIMIT + 1), h.present], present: a.next, future: [], group: a.group ?? null };
    }
    case "end-group":
      return h.group === null ? h : { ...h, group: null };
    case "undo": {
      const previous = h.past.at(-1);
      return previous ? { past: h.past.slice(0, -1), present: previous, future: [h.present, ...h.future], group: null } : h;
    }
    case "redo": {
      const [next, ...rest] = h.future;
      return next ? { past: [...h.past, h.present], present: next, future: rest, group: null } : h;
    }
    case "reset":
      return initial(a.next);
  }
}

export function useHistory(start: Definition) {
  const [h, dispatch] = useReducer(reduce, start, initial);
  const set = useCallback((next: Definition, group?: string) => dispatch({ type: "set", next, group }), []);
  const endGroup = useCallback(() => dispatch({ type: "end-group" }), []);
  const undo = useCallback(() => dispatch({ type: "undo" }), []);
  const redo = useCallback(() => dispatch({ type: "redo" }), []);
  return { definition: h.present, canUndo: h.past.length > 0, canRedo: h.future.length > 0, set, endGroup, undo, redo };
}
