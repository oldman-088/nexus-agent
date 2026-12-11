import { ExternalLink, Loader2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Ltr } from "@/components/ui/Ltr";
import { Markdown } from "@/components/ui/Markdown";
import { useAgents, useApprovals } from "../../backend/api/queries";
import { useMission } from "../../backend/api/teamQueries";
import { MissionControls } from "../../missions/MissionControls";
import { ACTIVE_MISSION, SUCCEEDED, MISSION_TONE, TASK_STATE_TONE, TASK_TONE } from "../../missions/statusTone";
import { ApprovalActions } from "./ApprovalActions";

interface FormedWorker {
  agent_id: string;
  name: string;
  role: string;
}
const asList = (v: unknown): Array<Record<string, unknown>> => (Array.isArray(v) ? (v as Array<Record<string, unknown>>) : []);

/**
 * A mission inside the manager chat: who was chosen, what each worker is doing, retries and failures, merge approvals
 * and the final report. Everything shown comes from the mission's own records (nothing is invented).
 */
export function MissionBlock({ missionId }: { missionId: string }) {
  const { t } = useTranslation();
  const detail = useMission(missionId).data;
  const agents = useAgents().data;
  const approvals = useApprovals("pending").data;
  if (!detail) return null;
  const { mission, tasks, pull_requests: prs } = detail;
  const name = (id: string | null): string => (id ? agents?.find((a) => a.id === id)?.name ?? "" : "");
  const formed = mission.formed ?? null;
  const workers = asList(formed?.workers) as unknown as FormedWorker[];
  const missing = asList(formed?.missing).map((m) => String(m.role ?? ""));
  const fallback = typeof formed?.fallback === "string" ? formed.fallback : "";
  const live = tasks.filter((x) => x.status !== "replaced");
  const mergeApprovals = (approvals ?? []).filter((a) => a.run_id === mission.run_id);
  const active = ACTIVE_MISSION.has(mission.status);

  return (
    <article className="flex flex-col gap-3 rounded-nx-lg border border-nx-border bg-nx-surface p-4" data-testid="mission-block" data-mission-status={mission.status}>
      <header className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold" dir="auto">{mission.title}</h3>
        <Badge tone={MISSION_TONE[mission.status]}>{t(`missions.status.${mission.status}`)}</Badge>
        {active && mission.status !== "awaiting_clarification" && mission.status !== "awaiting_plan_approval" && mission.status !== "paused" ? (
          <Loader2 className="size-4 animate-spin text-nx-muted" aria-hidden="true" />
        ) : null}
        <Link to={`/missions/${mission.id}`} className="ms-auto inline-flex items-center gap-1 text-xs text-nx-accent underline">
          <ExternalLink className="size-3" aria-hidden="true" />
          {t("chat.mission.open")}
        </Link>
      </header>

      {workers.length > 0 ? (
        <section data-testid="mission-team">
          <p className="text-xs font-medium text-nx-muted">{t("chat.mission.team")}</p>
          <ul className="mt-1 flex flex-wrap gap-2">
            {workers.map((w) => (
              <li key={w.agent_id}><Badge tone="info">{w.name} · <Ltr>{w.role}</Ltr></Badge></li>
            ))}
          </ul>
        </section>
      ) : null}
      {missing.length > 0 ? <p role="status" className="text-xs text-nx-warning" data-testid="mission-missing">{t("chat.mission.missing", { roles: missing.join(", ") })}</p> : null}
      {fallback ? <p role="status" className="text-xs text-nx-warning">{t("chat.mission.fallback", { reason: fallback })}</p> : null}

      {live.length > 0 ? (
        <ul className="flex flex-col gap-1" data-testid="mission-tasks">
          {live.map((task) => (
            <li key={task.id} className="flex flex-wrap items-center gap-2 text-sm">
              <Badge tone={TASK_STATE_TONE[task.state ?? ""] ?? TASK_TONE[task.status]}>{t(`missions.taskStatus.${task.state ?? task.status}`, { defaultValue: t(`missions.taskStatus.${task.status}`) })}</Badge>
              <span dir="auto">{task.title}</span>
              {name(task.assigned_agent_id) ? <span className="text-xs text-nx-muted">· {name(task.assigned_agent_id)}</span> : null}
              {task.attempts > 1 ? <span className="text-xs text-nx-warning">{t("chat.mission.attempt", { n: task.attempts })}</span> : null}
              {task.status === "failed" && task.error ? <Ltr className="text-xs text-nx-danger">{task.error.code}</Ltr> : null}
              {task.pr_id ? <span className="text-xs text-nx-muted">PR {prs.find((p) => p.id === task.pr_id)?.status ?? ""}</span> : null}
            </li>
          ))}
        </ul>
      ) : null}

      {mergeApprovals.map((a) => (
        <section key={a.id} className="flex flex-col gap-2 rounded-nx-md border border-nx-warning bg-nx-warning-bg p-3 text-nx-warning" data-testid="mission-merge-approval">
          <p className="text-sm font-medium" dir="auto">{t("chat.mission.mergeApproval", { title: String((a.input as Record<string, unknown>).title ?? a.tool) })}</p>
          <ApprovalActions approvalId={a.id} compact />
        </section>
      ))}

      <MissionControls mission={mission} />

      {SUCCEEDED.has(mission.status) && mission.summary ? (
        <section data-testid="mission-final">
          <p className="text-xs font-medium text-nx-muted">{t("chat.mission.final")}</p>
          <Markdown text={mission.summary} />
        </section>
      ) : null}
    </article>
  );
}
