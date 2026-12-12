import { afterEach, describe, expect, it, vi } from "vitest";
import * as client from "./client";
import { allRunEvents } from "./queries";

const event = (seq: number) => ({ seq }) as never;

describe("the events of a long run", () => {
  afterEach(() => vi.restoreAllMocks());

  it("loads every page of a long history", async () => {
    const all = Array.from({ length: 2500 }, (_, i) => event(i + 1));
    const asked: string[] = [];
    vi.spyOn(client, "api").mockImplementation((async (path: string) => {
      asked.push(path);
      const after = Number(new URL(path, "http://x").searchParams.get("after"));
      return { events: all.filter((e) => (e as { seq: number }).seq > after).slice(0, 1000) };
    }) as never);
    const got = await allRunEvents("run_1");
    expect(got).toHaveLength(2500);
    expect(asked).toHaveLength(3);
    expect(got.at(-1)).toEqual({ seq: 2500 });
  });
});
