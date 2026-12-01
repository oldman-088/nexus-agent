import { z } from "zod";
import contract from "../../../../../packages/contracts/workflow.schema.json";
import { layoutGraph } from "@/lib/graphLayout";
import * as validators from "./generated/validators";

export const NODE_W = 190;
export const NODE_H = 64;

export const NodeSchema = z.object({
  id: z.string(),
  type: z.string(),
  label: z.string().optional(),
  config: z.record(z.string(), z.unknown()),
  position: z.object({ x: z.number(), y: z.number() }).optional(),
});
export const EdgeSchema = z.object({ id: z.string(), source: z.string(), target: z.string(), branch: z.string().nullable().optional() });
export const DefinitionSchema = z.object({ schema_version: z.literal(1), nodes: z.array(NodeSchema), edges: z.array(EdgeSchema) });
export type Definition = z.infer<typeof DefinitionSchema>;
export type WNode = z.infer<typeof NodeSchema>;
export type WEdge = z.infer<typeof EdgeSchema>;

export interface FieldSchema {
  type: string;
  title: string;
  default?: unknown;
  enum?: string[];
  "x-widget"?: string;
}
export interface NodeType {
  category: string;
  branches: string[];
  config: { properties: Record<string, FieldSchema>; required: string[] };
}
export const NODE_TYPES = contract["x-node-types"] as unknown as Record<string, NodeType>;

export function configErrors(type: string, config: unknown): string[] {
  const validate = (validators as unknown as Record<string, validators.Validator>)[type];
  if (!validate || validate(config)) return [];
  return (validate.errors ?? []).map((e) => `${e.instancePath.slice(1) || String(e.params?.missingProperty ?? "")} ${e.message ?? ""}`.trim());
}

export function defaultConfig(type: string): Record<string, unknown> {
  const props = NODE_TYPES[type]?.config.properties ?? {};
  const required = new Set(NODE_TYPES[type]?.config.required ?? []);
  const out: Record<string, unknown> = {};
  for (const [name, f] of Object.entries(props)) {
    if (f.default !== undefined) out[name] = structuredClone(f.default);
    else if (required.has(name)) out[name] = f.type === "array" ? [] : f.type === "object" ? {} : f.type === "integer" ? 1 : f.type === "boolean" ? false : "";
  }
  return out;
}

export function freeId(base: string, taken: Set<string>): string {
  const stem = base.replace(/_\d+$/, "").slice(0, 34) || "node";
  if (!taken.has(stem)) return stem;
  let n = 2;
  while (taken.has(`${stem}_${n}`)) n += 1;
  return `${stem}_${n}`;
}

export function addNode(d: Definition, type: string, position: { x: number; y: number }): { definition: Definition; id: string } {
  const id = freeId(type, new Set(d.nodes.map((n) => n.id)));
  return { id, definition: { ...d, nodes: [...d.nodes, { id, type, label: "", config: defaultConfig(type), position }] } };
}

export function connect(d: Definition, source: string, target: string, branch: string | null): Definition {
  if (source === target || d.edges.some((e) => e.source === source && e.target === target && (e.branch ?? null) === branch)) return d;
  const id = freeId(`${source}-${target}${branch ? `-${branch}` : ""}`, new Set(d.edges.map((e) => e.id)));
  return { ...d, edges: [...d.edges, { id, source, target, branch }] };
}

export function removeItems(d: Definition, nodes: Set<string>, edges: Set<string> = new Set()): Definition {
  return {
    ...d,
    nodes: d.nodes.filter((n) => !nodes.has(n.id)),
    edges: d.edges.filter((e) => !edges.has(e.id) && !nodes.has(e.source) && !nodes.has(e.target)),
  };
}

export interface Clip {
  nodes: WNode[];
  edges: WEdge[];
}

/** The selected nodes and the connections between them. Start is unique, so it is never copied. */
export function copy(d: Definition, ids: Set<string>): Clip {
  const nodes = d.nodes.filter((n) => ids.has(n.id) && n.type !== "start");
  const kept = new Set(nodes.map((n) => n.id));
  return structuredClone({ nodes, edges: d.edges.filter((e) => kept.has(e.source) && kept.has(e.target)) });
}

/** Paste with new ids; `{{refs}}` between pasted nodes follow the new names. */
export function paste(d: Definition, clip: Clip, offset = 40): { definition: Definition; ids: string[] } {
  const taken = new Set(d.nodes.map((n) => n.id));
  const names = new Map<string, string>();
  for (const n of clip.nodes) {
    const id = freeId(n.id, taken);
    taken.add(id);
    names.set(n.id, id);
  }
  const rewrite = (v: unknown): unknown => {
    if (typeof v === "string") return v.replace(/\{\{(\s*)([A-Za-z0-9_-]+)/g, (all, space: string, ref: string) => (names.has(ref) ? `{{${space}${names.get(ref)}` : all));
    if (Array.isArray(v)) return v.map(rewrite);
    if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, rewrite(x)]));
    return v;
  };
  let out: Definition = {
    ...d,
    nodes: [
      ...d.nodes,
      ...clip.nodes.map((n) => ({
        ...n,
        id: names.get(n.id) as string,
        config: rewrite(n.config) as Record<string, unknown>,
        position: { x: (n.position?.x ?? 0) + offset, y: (n.position?.y ?? 0) + offset },
      })),
    ],
  };
  for (const e of clip.edges) out = connect(out, names.get(e.source) as string, names.get(e.target) as string, e.branch ?? null);
  return { definition: out, ids: [...names.values()] };
}

export function autoLayout(d: Definition): Definition {
  const pos = layoutGraph(
    d.nodes.map((n) => ({ id: n.id, width: NODE_W, height: NODE_H })),
    d.edges.map((e) => ({ from: e.source, to: e.target })),
  );
  return { ...d, nodes: d.nodes.map((n) => ({ ...n, position: pos[n.id] ?? n.position })) };
}
