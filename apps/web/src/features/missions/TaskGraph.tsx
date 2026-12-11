import { MarkerType, type Edge, type Node } from "@xyflow/react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { FlowCanvas } from "@/components/ui/FlowCanvas";
import { layoutGraph } from "@/lib/graphLayout";
import type { Task } from "../backend/api/teamSchemas";

const W = 210;
const H = 64;
const BORDER: Record<Task["status"], string> = {
  pending: "var(--nx-border)",
  running: "var(--nx-accent)",
  unresolved: "var(--nx-warning)",
  completed: "var(--nx-success)",
  failed: "var(--nx-danger)",
  replaced: "var(--nx-border)",
  cancelled: "var(--nx-border)",
};

/** The mission's task DAG. Independent tasks sit side by side (they run in parallel). */
export function TaskGraph({ tasks, onSelect }: { tasks: Task[]; onSelect(id: string): void }) {
  const { t } = useTranslation();
  const { nodes, edges } = useMemo(() => {
    const visible = tasks.filter((x) => x.status !== "replaced");
    const byId = new Set(visible.map((x) => x.id));
    const links = visible.flatMap((x) => x.depends_on.filter((d) => byId.has(d)).map((d) => ({ from: d, to: x.id })));
    const pos = layoutGraph(visible.map((x) => ({ id: x.id, width: W, height: H })), links);
    const nodes: Node[] = visible.map((x) => ({
      id: x.id,
      position: pos[x.id] ?? { x: 0, y: 0 },
      width: W,
      height: H,
      data: { label: `${x.key} · ${x.title}` },
      style: { width: W, height: H, background: "var(--nx-surface-2)", color: "var(--nx-text)", border: `2px solid ${BORDER[x.status]}`, borderRadius: "var(--nx-radius-md)", fontSize: 12 },
      ariaLabel: `${x.key} ${x.title}: ${t(`missions.taskStatus.${x.status}`)}`,
    }));
    const edges: Edge[] = links.map((l) => ({
      id: `${l.from}-${l.to}`,
      source: l.from,
      target: l.to,
      animated: visible.find((v) => v.id === l.to)?.status === "running",
      markerEnd: { type: MarkerType.ArrowClosed },
    }));
    return { nodes, edges };
  }, [tasks, t]);
  return <FlowCanvas nodes={nodes} edges={edges} onNodeClick={onSelect} label={t("missions.graphLabel")} />;
}
