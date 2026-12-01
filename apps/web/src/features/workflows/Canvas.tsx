import "@xyflow/react/dist/style.css";
import { Background, Controls, type Edge, MiniMap, type OnNodesChange, ReactFlow, useReactFlow, type XYPosition } from "@xyflow/react";
import { type DragEvent, useCallback, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import type { Issue, NodeRecord } from "./api";
import { connect, type Definition, NODE_H, NODE_W, removeItems } from "./model";
import { StudioNode, type StudioFlowNode } from "./StudioNode";

const nodeTypes = { studio: StudioNode };
export const DRAG_TYPE = "application/x-nexus-node";

export interface Selection {
  nodes: Set<string>;
  edges: Set<string>;
}

interface Props {
  definition: Definition;
  selection: Selection;
  onSelection(next: Selection): void;
  onChange(next: Definition, group?: string): void;
  onDragEnd(): void;
  onDropNode(type: string, position: { x: number; y: number }): void;
  onMenu(at: { x: number; y: number }, nodeId: string | null): void;
  issues: Issue[];
  records: Record<string, NodeRecord>;
  readOnly: boolean;
}

/** The editable graph. The definition is the source of truth; the canvas only reports intentions. */
export function Canvas({ definition, selection, onSelection, onChange, onDragEnd, onDropNode, onMenu, issues, records, readOnly }: Props) {
  const { t } = useTranslation();
  const flow = useReactFlow();
  const [sizes, setSizes] = useState<Record<string, { width: number; height: number }>>({});

  const nodes = useMemo<StudioFlowNode[]>(
    () =>
      definition.nodes.map((n) => ({
        id: n.id,
        type: "studio",
        position: n.position ?? { x: 0, y: 0 },
        width: NODE_W,
        height: NODE_H,
        measured: sizes[n.id],
        selected: selection.nodes.has(n.id),
        ariaLabel: `${t(`studio.node.${n.type}`)} ${n.id}`,
        data: { type: n.type, label: n.label ?? "", problems: issues.filter((i) => i.node_id === n.id).map((i) => i.message), status: records[n.id]?.status },
      })),
    [definition.nodes, selection.nodes, sizes, issues, records, t],
  );
  const edges = useMemo<Edge[]>(
    () =>
      definition.edges.map((e) => ({
        id: e.id,
        source: e.source,
        target: e.target,
        sourceHandle: e.branch ?? null,
        label: e.branch ? t(`studio.branch.${e.branch}`) : undefined,
        selected: selection.edges.has(e.id),
        animated: records[e.target]?.status === "running",
        className: issues.some((i) => i.edge_id === e.id) ? "nx-edge-invalid" : undefined,
      })),
    [definition.edges, selection.edges, records, issues, t],
  );

  const onNodesChange = useCallback<OnNodesChange<StudioFlowNode>>(
    (changeset) => {
      const moved = new Map<string, XYPosition>();
      const resized: Record<string, { width: number; height: number }> = {};
      const picked = new Set(selection.nodes);
      let reselected = false;
      for (const c of changeset.toArray()) {
        if (c.type === "position" && c.position) moved.set(c.id, c.position);
        else if (c.type === "dimensions" && c.dimensions) resized[c.id] = c.dimensions;
        else if (c.type === "select") {
          reselected = true;
          if (c.selected) picked.add(c.id);
          else picked.delete(c.id);
        }
      }
      if (Object.keys(resized).length > 0) setSizes((old) => ({ ...old, ...resized }));
      if (reselected) onSelection({ nodes: picked, edges: selection.edges });
      if (!readOnly && moved.size > 0)
        onChange({ ...definition, nodes: definition.nodes.map((n) => ({ ...n, position: moved.get(n.id) ?? n.position })) }, "drag");
    },
    [definition, selection, onSelection, onChange, readOnly],
  );

  const onDrop = (e: DragEvent): void => {
    const type = e.dataTransfer.getData(DRAG_TYPE);
    if (!type || readOnly) return;
    e.preventDefault();
    const p = flow.screenToFlowPosition({ x: e.clientX, y: e.clientY });
    onDropNode(type, { x: p.x - NODE_W / 2, y: p.y - NODE_H / 2 });
  };

  return (
    <div dir="ltr" role="group" aria-label={t("studio.canvas")} className="size-full" data-testid="studio-canvas" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
      <ReactFlow
        nodes={nodes}
        edges={edges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.35, maxZoom: 1 }}
        minZoom={0.2}
        maxZoom={2}
        deleteKeyCode={null}
        nodesDraggable={!readOnly}
        nodesConnectable={!readOnly}
        onNodesChange={onNodesChange}
        onNodeDragStop={onDragEnd}
        onSelectionDragStop={onDragEnd}
        onEdgesChange={(changeset) => {
          const picked = new Set(selection.edges);
          let reselected = false;
          for (const c of changeset.toArray()) {
            if (c.type !== "select") continue;
            reselected = true;
            if (c.selected) picked.add(c.id);
            else picked.delete(c.id);
          }
          if (reselected) onSelection({ nodes: selection.nodes, edges: picked });
        }}
        onConnect={(c) => !readOnly && onChange(connect(definition, c.source, c.target, c.sourceHandle ?? null))}
        onReconnect={(old, c) => !readOnly && onChange(connect(removeItems(definition, new Set(), new Set([old.id])), c.source, c.target, c.sourceHandle ?? null))}
        onNodeContextMenu={(e, n) => {
          e.preventDefault();
          onMenu({ x: e.clientX, y: e.clientY }, n.id);
        }}
        onPaneContextMenu={(e) => {
          e.preventDefault();
          onMenu({ x: e.clientX, y: e.clientY }, null);
        }}
        ariaLabelConfig={{ "controls.zoomIn.ariaLabel": t("flow.zoomIn"), "controls.zoomOut.ariaLabel": t("flow.zoomOut"), "controls.fitView.ariaLabel": t("flow.fit") }}
      >
        <Background />
        <Controls showInteractive={false} />
        {/* small, so it does not hide nodes */}
        <MiniMap pannable zoomable ariaLabel={t("flow.minimap")} style={{ width: 112, height: 76 }} />
      </ReactFlow>
    </div>
  );
}
