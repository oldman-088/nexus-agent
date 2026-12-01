import type { Edge, Node } from "@xyflow/react";
import { MarkerType } from "@xyflow/react";
import { toPng } from "html-to-image";
import { Download, ExternalLink } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { FlowCanvas } from "@/components/ui/FlowCanvas";
import { Ltr } from "@/components/ui/Ltr";
import { formatDateTime } from "@/lib/format";
import { layoutGraph } from "@/lib/graphLayout";
import { useAgents } from "../backend/api/queries";
import { useBusMessages } from "../backend/api/teamQueries";
import type { BusMessage, Mission, TeamMember } from "../backend/api/teamSchemas";

const W = 170;
const H = 56;
const LIVE_MS = 4000;
const pairId = (a: string, b: string): string => `${a}__${b}`;

function ideLinks(repo: string): Array<{ id: string; href: string }> {
  const p = encodeURI(repo);
  return [
    { id: "vscode", href: `vscode://file/${p}` },
    { id: "jetbrains", href: `jetbrains://idea/open?file=${p}` },
    { id: "auto", href: `vscode://file/${p}` }, // auto-detect: the OS opens whichever editor registered the scheme (VS Code first)
  ];
}

function AgentDrawer({ member, mission, onClose }: { member: TeamMember; mission: Mission; onClose(): void }) {
  const { t } = useTranslation();
  const agents = useAgents();
  const a = agents.data?.find((x) => x.id === member.agent_id);
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())} title={member.agent_name} description={t("flow.drawerHelp")} size="md">
      <div className="flex flex-col gap-3 p-5 text-sm" data-testid="agent-drawer">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
          <dt className="text-nx-muted">{t("teams.role")}</dt><dd><Ltr>{member.role}</Ltr></dd>
          <dt className="text-nx-muted">{t("agents.version")}</dt><dd>v{a?.current_version ?? "?"}</dd>
          <dt className="text-nx-muted">{t("agents.goal")}</dt><dd dir="auto">{a?.spec.goal || "—"}</dd>
          <dt className="text-nx-muted">{t("agents.connection")}</dt><dd><Ltr>{a?.spec.connection_id ?? "—"}</Ltr></dd>
        </dl>
        <section>
          <h3 className="mb-1 font-semibold">{t("agents.instructions")}</h3>
          <p className="whitespace-pre-wrap rounded-nx-md bg-nx-surface-2 p-3" dir="auto">{a?.spec.instructions || t("flow.noInstructions")}</p>
        </section>
        {mission.repo_path ? (
          <div className="flex flex-wrap items-center gap-2" role="group" aria-label={t("flow.openInIde")}>
            <span className="text-nx-muted">{t("flow.openInIde")}:</span>
            {ideLinks(mission.repo_path).map((l) => (
              <a key={l.id} href={l.href} className="inline-flex h-8 items-center gap-1 rounded-nx-md border border-nx-border bg-nx-surface-2 px-3 hover:bg-nx-surface-3" data-testid={`ide-${l.id}`}>
                <ExternalLink className="size-3.5" aria-hidden="true" />
                {t(`flow.ide.${l.id}`)}
              </a>
            ))}
          </div>
        ) : null}
      </div>
    </Dialog>
  );
}

const NO_MESSAGES: BusMessage[] = [];

/** Live Agent Flow: the team as a graph; an edge lights up while its agents exchange messages. */
export function AgentFlow({ mission, members }: { mission: Mission; members: TeamMember[] }) {
  const { t } = useTranslation();
  const messages = useBusMessages(mission.id).data ?? NO_MESSAGES;
  const [now, setNow] = useState(() => Date.now());
  const [edgeOpen, setEdgeOpen] = useState<string | null>(null);
  const [agentOpen, setAgentOpen] = useState<string | null>(null);
  const holder = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const id = setInterval(() => {
      if (document.visibilityState === "visible") setNow(Date.now());
    }, 1000);
    return () => clearInterval(id);
  }, []);

  const byPair = useMemo(() => {
    const m = new Map<string, BusMessage[]>();
    for (const x of messages) {
      if (x.kind !== "direct" || !x.sender_agent_id || !x.recipient_agent_id) continue;
      const k = pairId(x.sender_agent_id, x.recipient_agent_id);
      m.set(k, [...(m.get(k) ?? []), x]);
    }
    return m;
  }, [messages]);

  const { nodes, edges } = useMemo(() => {
    const manager = members.find((x) => x.role === "manager");
    const reviewer = members.find((x) => x.role === "reviewer");
    const workers = members.filter((x) => x.role !== "manager" && x.role !== "reviewer");
    const struct: Array<[string, string]> = [];
    for (const w of workers) {
      if (manager) struct.push([manager.agent_id, w.agent_id]);
      if (reviewer) struct.push([w.agent_id, reviewer.agent_id]);
    }
    const pos = layoutGraph(members.map((x) => ({ id: x.agent_id, width: W, height: H })), struct.map(([from, to]) => ({ from, to })));
    const nodes: Node[] = members.map((x) => ({
      id: x.agent_id, position: pos[x.agent_id] ?? { x: 0, y: 0 }, width: W, height: H, data: { label: `${x.agent_name} · ${x.role}` },
      style: { width: W, height: H, background: "var(--nx-surface-2)", color: "var(--nx-text)", border: `3px solid ${x.avatar_color}`, borderRadius: "var(--nx-radius-md)", fontSize: 12 },
      ariaLabel: `${x.agent_name}, ${x.role}`,
    }));
    const keys = new Set<string>([...struct.map(([a, b]) => pairId(a, b)), ...byPair.keys()]);
    const edges: Edge[] = [...keys].filter((k) => k.split("__").every((id) => members.some((m) => m.agent_id === id))).map((k) => {
      const [source, target] = k.split("__") as [string, string];
      const list = byPair.get(k) ?? [];
      const last = list.at(-1);
      const live = last ? now - last.created_at * 1000 < LIVE_MS : false;
      return { id: k, source, target, animated: live, label: list.length ? String(list.length) : undefined, markerEnd: { type: MarkerType.ArrowClosed }, style: { strokeWidth: live ? 3 : 1.5 } };
    });
    return { nodes, edges };
  }, [members, byPair, now]);

  const exportPng = (): void => {
    if (!holder.current) return;
    void toPng(holder.current, { backgroundColor: getComputedStyle(document.body).getPropertyValue("--nx-surface").trim() || undefined, pixelRatio: 2 }).then((url) => {
      const a = document.createElement("a");
      a.href = url;
      a.download = `agent-flow-${mission.id}.png`;
      a.click();
    });
  };

  const edgeMessages = edgeOpen ? (byPair.get(edgeOpen) ?? []) : [];
  const name = (id: string | null): string => members.find((m) => m.agent_id === id)?.agent_name ?? "—";
  const agent = members.find((m) => m.agent_id === agentOpen);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-2">
        <p className="flex-1 text-sm text-nx-muted">{t("flow.help")}</p>
        <Button size="sm" onClick={exportPng} data-testid="export-png"><Download className="size-4" aria-hidden="true" />{t("flow.exportPng")}</Button>
      </div>
      <div ref={holder}><FlowCanvas nodes={nodes} edges={edges} onNodeClick={setAgentOpen} onEdgeClick={setEdgeOpen} label={t("flow.label")} /></div>
      {edgeOpen ? (
        <Dialog open onOpenChange={(o) => (o ? undefined : setEdgeOpen(null))} title={t("flow.messagesBetween", { from: name(edgeOpen.split("__")[0] ?? null), to: name(edgeOpen.split("__")[1] ?? null) })} size="md">
          <ul className="flex flex-col gap-2 p-5 text-sm" data-testid="edge-messages">
            {edgeMessages.length === 0 ? <li className="text-nx-muted">{t("flow.noMessages")}</li> : edgeMessages.map((m) => (
              <li key={m.id} className="rounded-nx-md bg-nx-surface-2 p-2"><span className="text-xs text-nx-muted">{formatDateTime(m.created_at)}</span><p dir="auto">{m.content}</p></li>
            ))}
          </ul>
        </Dialog>
      ) : null}
      {agent ? <AgentDrawer member={agent} mission={mission} onClose={() => setAgentOpen(null)} /> : null}
    </div>
  );
}
