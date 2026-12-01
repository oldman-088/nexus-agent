import { MarkerType, type Edge, type Node } from "@xyflow/react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { FlowCanvas } from "@/components/ui/FlowCanvas";
import { layoutGraph } from "@/lib/graphLayout";
import { useOrgMap } from "../backend/api/teamQueries";

const W = 170;
const H = 52;

/** Org map: teams → their agents → the connection each agent uses. */
export function OrgMapPage() {
  const { t } = useTranslation();
  const map = useOrgMap();
  const { nodes, edges } = useMemo(() => {
    if (!map.data) return { nodes: [] as Node[], edges: [] as Edge[] };
    const d = map.data;
    const ids: Array<{ id: string; label: string; kind: "team" | "agent" | "conn"; color?: string }> = [
      ...d.teams.map((x) => ({ id: x.id, label: `${x.name} · ${t(`teams.pattern.${x.pattern}`)}`, kind: "team" as const })),
      ...d.agents.map((x) => ({ id: x.id, label: x.name, kind: "agent" as const, color: x.avatar_color })),
      ...d.connections.map((x) => ({ id: x.id, label: `${x.name} (${t(`platform.kind.${x.kind}`)})`, kind: "conn" as const })),
    ];
    const links: Array<{ from: string; to: string }> = [];
    for (const team of d.teams) for (const m of team.members) links.push({ from: team.id, to: m.agent_id });
    for (const a of d.agents) if (a.connection_id) links.push({ from: a.id, to: a.connection_id });
    const pos = layoutGraph(ids.map((n) => ({ id: n.id, width: W, height: H })), links);
    const nodes: Node[] = ids.map((n) => ({
      id: n.id, position: pos[n.id] ?? { x: 0, y: 0 }, width: W, height: H, data: { label: n.label },
      style: { width: W, height: H, fontSize: 12, background: "var(--nx-surface-2)", color: "var(--nx-text)", borderRadius: "var(--nx-radius-md)", border: n.kind === "agent" ? `3px solid ${n.color}` : n.kind === "team" ? "2px solid var(--nx-accent)" : "2px dashed var(--nx-border)" },
      ariaLabel: `${t(`orgmap.kind.${n.kind}`)}: ${n.label}`,
    }));
    const edges: Edge[] = links.map((l) => ({ id: `${l.from}-${l.to}`, source: l.from, target: l.to, markerEnd: { type: MarkerType.ArrowClosed } }));
    return { nodes, edges };
  }, [map.data, t]);

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-4">
      <header>
        <h1 className="text-2xl font-semibold">{t("orgmap.title")}</h1>
        <p className="mt-1 text-sm text-nx-muted">{t("orgmap.subtitle")}</p>
      </header>
      {map.isPending ? <LoadingRows /> : map.isError ? <ErrorState message={t("errors.generic")} onRetry={() => void map.refetch()} /> : nodes.length === 0 ? (
        <EmptyState title={t("orgmap.emptyTitle")} description={t("orgmap.emptyHelp")} action={<Link to="/agents/new" className="text-nx-accent underline">{t("dashboard.createAgent")}</Link>} />
      ) : (
        <>
          <FlowCanvas nodes={nodes} edges={edges} label={t("orgmap.label")} height="32rem" />
          {map.data && map.data.active_missions.length > 0 ? (
            <section aria-labelledby="active" className="text-sm">
              <h2 id="active" className="mb-1 font-semibold">{t("orgmap.activeMissions")}</h2>
              <ul className="flex flex-col gap-1">{map.data.active_missions.map((m) => <li key={m.id}><Link className="text-nx-accent underline" to={`/missions/${m.id}`}>{m.title}</Link> · {t(`missions.status.${m.status}`)}</li>)}</ul>
            </section>
          ) : null}
        </>
      )}
    </div>
  );
}
