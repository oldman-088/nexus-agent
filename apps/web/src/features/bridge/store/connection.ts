import { create } from "zustand";

export type EventStreamStatus = "idle" | "connecting" | "open" | "closed" | "unauthorized";

export const useEventStream = create<{ status: EventStreamStatus; set(status: EventStreamStatus): void }>()((set) => ({
  status: "idle",
  set: (status) => set({ status }),
}));
