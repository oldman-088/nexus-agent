import { describe, expect, it } from "vitest";
import { initial, reduce } from "./history";
import { addNode, autoLayout, configErrors, connect, copy, defaultConfig, type Definition, freeId, paste, removeItems } from "./model";

const base: Definition = {
  schema_version: 1,
  nodes: [
    { id: "start", type: "start", config: {}, position: { x: 0, y: 0 } },
    { id: "calc", type: "tool", config: { tool: "calculator", arguments: {} }, position: { x: 0, y: 100 } },
    { id: "end", type: "end", config: { output: "{{calc.result}} {{start}}" }, position: { x: 0, y: 200 } },
  ],
  edges: [
    { id: "a", source: "start", target: "calc" },
    { id: "b", source: "calc", target: "end" },
  ],
};

describe("workflow model", () => {
  it("creates unique ids and schema defaults", () => {
    expect(freeId("calc", new Set(["calc", "calc_2"]))).toBe("calc_3");
    expect(defaultConfig("merge")).toEqual({ mode: "object" });
    expect(addNode(base, "end", { x: 1, y: 1 }).id).toBe("end_2");
  });

  it("validates node config with the compiled schema", () => {
    expect(configErrors("tool", { tool: "calculator", arguments: {} })).toEqual([]);
    expect(configErrors("agent", { prompt: "x" })[0]).toContain("agent_id");
    expect(configErrors("merge", { mode: "zip" })).toHaveLength(1);
  });

  it("connects once and removes a node with its connections", () => {
    expect(connect(base, "start", "calc", null)).toBe(base);
    expect(connect(base, "start", "start", null)).toBe(base);
    expect(removeItems(base, new Set(["calc"])).edges).toEqual([]);
  });

  it("pastes copies with new ids and rewritten references, never a second Start", () => {
    const clip = copy(base, new Set(["start", "calc", "end"]));
    expect(clip.nodes.map((n) => n.id)).toEqual(["calc", "end"]);
    const { definition, ids } = paste(base, clip);
    expect(ids).toEqual(["calc_2", "end_2"]);
    expect(definition.nodes.at(-1)?.config.output).toBe("{{calc_2.result}} {{start}}");
    expect(definition.edges).toHaveLength(3);
  });

  it("lays nodes out top to bottom", () => {
    const [a, b, c] = autoLayout(base).nodes.map((n) => n.position?.y ?? 0);
    expect(a).toBeLessThan(b as number);
    expect(b).toBeLessThan(c as number);
  });
});

describe("history", () => {
  it("undoes and redoes, grouping continuous edits", () => {
    const v = (id: string): Definition => ({ ...base, nodes: [{ id, type: "start", config: {} }] });
    let h = initial(v("0"));
    h = reduce(h, { type: "set", next: v("1"), group: "typing" });
    h = reduce(h, { type: "set", next: v("2"), group: "typing" });
    h = reduce(h, { type: "set", next: v("3") });
    h = reduce(h, { type: "undo" });
    expect(h.present.nodes[0]?.id).toBe("2");
    h = reduce(h, { type: "undo" });
    expect(h.present.nodes[0]?.id).toBe("0");
    h = reduce(h, { type: "redo" });
    expect(h.present.nodes[0]?.id).toBe("2");
    h = reduce(h, { type: "set", next: v("4") });
    expect(h.future).toEqual([]);
  });
});
