import { Handle, type Node, type NodeProps, Position } from "@xyflow/react";
import { AlertTriangle, CheckCircle2, CircleSlash, Clock, Loader2, XCircle } from "lucide-react";
import { useTranslation } from "react-i18next";
import { cn } from "@/lib/cn";
import type { NodeRecord } from "./api";
import { NODE_TYPES } from "./model";

export type StudioNodeData = Record<string, unknown> & { type: string; label: string; problems: string[]; status?: NodeRecord["status"] };
export type StudioFlowNode = Node<StudioNodeData, "studio">;

const RING: Record<NodeRecord["status"], string> = {
  running: "border-nx-info bg-nx-info-bg",
  waiting: "border-nx-warning bg-nx-warning-bg",
  completed: "border-nx-success bg-nx-success-bg",
  failed: "border-nx-danger bg-nx-danger-bg",
  skipped: "border-nx-border bg-nx-surface opacity-60",
  cancelled: "border-nx-border bg-nx-surface opacity-60",
};
const ICONS = { running: Loader2, waiting: Clock, completed: CheckCircle2, failed: XCircle, skipped: CircleSlash, cancelled: CircleSlash };

export function StudioNode({ id, data, selected }: NodeProps<StudioFlowNode>) {
  const { t } = useTranslation();
  const branches = NODE_TYPES[data.type]?.branches ?? [];
  const Icon = data.status ? ICONS[data.status] : null;
  return (
    <div
      data-testid={`node-${id}`}
      data-status={data.status ?? "idle"}
      data-problems={data.problems.length}
      className={cn(
        "flex size-full flex-col justify-center rounded-nx-md border-2 border-nx-border bg-nx-surface-2 px-3 text-nx-text",
        data.status && RING[data.status],
        data.problems.length > 0 && "border-nx-danger",
        selected && "outline-2 outline-offset-2 outline-nx-focus",
      )}
    >
      {data.type !== "start" ? <Handle type="target" position={Position.Top} /> : null}
      <div className="flex items-center gap-1.5" dir="auto">
        {Icon ? <Icon className={cn("size-3.5 shrink-0", data.status === "running" && "motion-safe:animate-spin")} aria-label={t(`studio.status.${data.status}`)} /> : null}
        <span className="truncate text-xs font-semibold">{data.label || t(`studio.node.${data.type}`)}</span>
        {data.problems.length > 0 ? (
          <span className="ms-auto text-nx-danger" title={data.problems.join("\n")}>
            <AlertTriangle className="size-3.5" aria-label={data.problems.join(" · ")} />
          </span>
        ) : null}
      </div>
      <bdi dir="ltr" className="truncate font-mono text-xs text-nx-muted">{id}</bdi>
      {data.type === "end" ? null : branches.length === 0 ? (
        <Handle type="source" position={Position.Bottom} />
      ) : (
        branches.map((b, i) => (
          <Handle key={b} id={b} type="source" position={Position.Bottom} style={{ insetInlineStart: `${((i + 1) * 100) / (branches.length + 1)}%` }} title={t(`studio.branch.${b}`)} data-testid={`handle-${id}-${b}`} />
        ))
      )}
    </div>
  );
}
