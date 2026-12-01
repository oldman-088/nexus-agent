import "@xyflow/react/dist/style.css";
import { Background, Controls, type Edge, MiniMap, type Node, ReactFlow, ReactFlowProvider } from "@xyflow/react";
import { useTranslation } from "react-i18next";

interface Props {
  nodes: Node[];
  edges: Edge[];
  onNodeClick?(id: string): void;
  onEdgeClick?(id: string): void;
  label: string;
  height?: string;
}

/** Read-only graph canvas (layout is computed by the caller). Diagrams are LTR islands in both directions. */
export function FlowCanvas({ nodes, edges, onNodeClick, onEdgeClick, label, height = "28rem" }: Props) {
  const { t } = useTranslation();
  return (
    <div dir="ltr" role="group" aria-label={label} style={{ height }} className="overflow-hidden rounded-nx-lg border border-nx-border bg-nx-surface" data-testid="flow-canvas">
      <ReactFlowProvider>
        <ReactFlow
          nodes={nodes}
          edges={edges}
          fitView
          fitViewOptions={{ padding: 0.2 }}
          nodesDraggable={false}
          nodesConnectable={false}
          minZoom={0.2}
          maxZoom={2}
          onNodeClick={(_e, n) => onNodeClick?.(n.id)}
          onEdgeClick={(_e, ed) => onEdgeClick?.(ed.id)}
          ariaLabelConfig={{ "controls.zoomIn.ariaLabel": t("flow.zoomIn"), "controls.zoomOut.ariaLabel": t("flow.zoomOut"), "controls.fitView.ariaLabel": t("flow.fit") }}
        >
          <Background />
          <Controls showInteractive={false} />
          <MiniMap pannable zoomable ariaLabel={t("flow.minimap")} />
        </ReactFlow>
      </ReactFlowProvider>
    </div>
  );
}
