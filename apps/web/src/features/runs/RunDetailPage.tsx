import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { ErrorState, LoadingRows } from "@/components/ui/States";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";
import { useRun, useRunAction, useRunEvents } from "../backend/api/queries";
import type { EventWire } from "../backend/api/schemas";
import { RUN_TONE } from "./RunsPage";

const GROUPS = ["all", "run", "node", "tool", "approval", "provider", "errors"] as const;
type Group = (typeof GROUPS)[number];

function inGroup(e: EventWire, g: Group): boolean {
  const t = e.event_type;
  if (g === "all") return true;
  if (g === "errors") return t.endsWith(".failed") || t === "run.paused";
  if (g === "run") return t.startsWith("run.") || t.startsWith("agent.") || t === "checkpoint.created";
  if (g === "node") return t.startsWith("workflow.node.");
  if (g === "tool") return t.startsWith("tool.");
  if (g === "approval") return t.startsWith("approval.");
  return t.startsWith("provider.") || t.startsWith("browser.") || t.startsWith("connection.");
}

/** The run timeline: every persisted event of one run, filterable, with a detail panel. */
export function RunDetailPage() {
  const { t } = useTranslation();
  const { id } = useParams();
  const run = useRun(id);
  const events = useRunEvents(id);
  const act = useRunAction();
  const [group, setGroup] = useState<Group>("all");
  const [selected, setSelected] = useState<string | null>(null);
  const shown = useMemo(() => (events.data ?? []).filter((e) => inGroup(e, group)), [events.data, group]);
  const current = shown.find((e) => e.event_id === selected) ?? null;

  if (run.isPending) return <LoadingRows />;
  if (run.isError) return <ErrorState message={t("runs.notFound")} />;
  const r = run.data.run;

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6">
      <header className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <Link to="/runs" className="text-sm text-nx-accent hover:underline">{t("runs.back")}</Link>
          <h1 className="mt-1 truncate text-xl font-semibold" dir="auto">{r.agent_id ? r.input : r.input || t("runs.workflowRun")}</h1>
          <p className="text-xs text-nx-muted"><Ltr>{r.id}</Ltr> · {formatDateTime(r.created_at)}</p>
        </div>
        <Badge tone={RUN_TONE[r.status]}>{t(`runStatus.${r.status}`)}</Badge>
        {r.status === "paused" && !r.agent_id ? (
          <Button variant="primary" size="sm" onClick={() => act.mutate({ id: r.id, action: "resume", resend: true })}>{t("runs.resume")}</Button>
        ) : null}
        {["queued", "running", "waiting_approval", "paused"].includes(r.status) ? (
          <Button variant="danger" size="sm" onClick={() => act.mutate({ id: r.id, action: "cancel" })}>{t("chat.cancel")}</Button>
        ) : null}
        {(events.data ?? []).some((e) => e.event_type === "workspace.updated") ? <Link className="text-sm text-nx-accent underline" to={`/workspaces/${r.id}`} data-testid="open-workspace">{t("workspace.openWorkspace")}</Link> : null}
        {r.conversation_id ? <Link className="text-sm text-nx-accent underline" to={`/chat?agent=${r.agent_id}&c=${r.conversation_id}`}>{t("runs.openChat")}</Link> : null}
      </header>
      {r.error ? (
        <p role="alert" className="rounded-nx-md border border-nx-danger bg-nx-danger-bg px-3 py-2 text-sm text-nx-danger"><Ltr>{r.error.code}</Ltr> — {r.error.message}</p>
      ) : null}
      <div className="grid gap-4 lg:grid-cols-[1fr_22rem]">
        <Card aria-labelledby="timeline">
          <CardHeader id="timeline" title={t("runs.timeline")} actions={
            <div role="group" aria-label={t("runs.filterEvents")} className="flex flex-wrap gap-1">
              {GROUPS.map((g) => (
                <Button key={g} size="sm" variant={group === g ? "primary" : "ghost"} aria-pressed={group === g} onClick={() => setGroup(g)}>{t(`runs.group.${g}`)}</Button>
              ))}
            </div>
          } />
          <CardBody>
            {events.isPending ? <LoadingRows /> : (
              <ol className="flex flex-col" data-testid="timeline">
                {shown.map((e) => (
                  <li key={e.event_id}>
                    <button type="button" onClick={() => setSelected(e.event_id)} aria-pressed={selected === e.event_id}
                      className={cn("flex w-full flex-wrap items-center gap-3 rounded-nx-sm px-2 py-1.5 text-start text-sm hover:bg-nx-surface-2", selected === e.event_id && "bg-nx-surface-3")}>
                      <span className="w-8 text-xs text-nx-muted">{e.sequence}</span>
                      <Ltr>{e.event_type}</Ltr>
                      {typeof e.payload.node_id === "string" ? <Badge><Ltr>{e.payload.node_id}</Ltr></Badge> : null}
                      <span className="ms-auto text-xs text-nx-muted"><Ltr mono={false}>{e.timestamp.slice(11, 19)}</Ltr></span>
                    </button>
                  </li>
                ))}
              </ol>
            )}
          </CardBody>
        </Card>
        <Card aria-labelledby="detail">
          <CardHeader id="detail" title={t("runs.detail")} />
          <CardBody>
            {current ? (
              <pre dir="ltr" className="max-h-[60vh] overflow-auto whitespace-pre-wrap font-mono text-xs" data-testid="event-detail">{JSON.stringify({ event_type: current.event_type, sequence: current.sequence, timestamp: current.timestamp, payload: current.payload }, null, 2)}</pre>
            ) : <p className="text-sm text-nx-muted">{t("runs.pickEvent")}</p>}
          </CardBody>
        </Card>
      </div>
    </div>
  );
}
