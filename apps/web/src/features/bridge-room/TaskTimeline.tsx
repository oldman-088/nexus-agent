import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Ltr } from "@/components/ui/Ltr";
import { formatNumber } from "@/lib/format";
import type { Task, TeamMember } from "../backend/api/teamSchemas";
import { TASK_STATE_TONE, TASK_TONE } from "../missions/statusTone";
import { timelineRows, timelineTotals } from "./timeline";

/** Every task with its worker, state and run time; updates as the backend's task events arrive. */
export function TaskTimeline({ tasks, members }: { tasks: Task[]; members: TeamMember[] }) {
  const { t } = useTranslation();
  const [now, setNow] = useState(() => Date.now() / 1000);
  const anyRunning = tasks.some((x) => x.status === "running");
  useEffect(() => {
    if (!anyRunning) return;
    const id = setInterval(() => document.visibilityState === "visible" && setNow(Date.now() / 1000), 1000);
    return () => clearInterval(id);
  }, [anyRunning]);
  const rows = timelineRows(tasks, members, now);
  if (rows.length === 0) return null;
  const totals = timelineTotals(rows);
  return (
    <section className="px-4 pb-4" aria-label={t("bridge.timeline.title")} data-testid="task-timeline">
      <p className="mb-2 text-xs text-nx-muted" data-testid="timeline-totals">
        {t("bridge.timeline.totals", { done: formatNumber(totals.done), total: formatNumber(totals.total), running: formatNumber(totals.running), failed: formatNumber(totals.failed) })}
      </p>
      <ul className="flex flex-col gap-1">
        {rows.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-2 text-sm" data-testid="timeline-row" data-status={r.status}>
            <Badge tone={TASK_STATE_TONE[r.state] ?? TASK_TONE[r.status]} data-state={r.state}>{t(`missions.taskStatus.${r.state}`, { defaultValue: t(`missions.taskStatus.${r.status}`) })}</Badge>
            <Ltr mono={false}>{r.key}</Ltr>
            <span dir="auto">{r.title}</span>
            {r.worker ? <span className="text-xs text-nx-muted">· {r.worker}</span> : null}
            {r.seconds !== null ? <span className="text-xs text-nx-muted" dir="ltr">{r.seconds}s</span> : null}
            {r.attempts > 1 ? <span className="text-xs text-nx-warning">{t("chat.mission.attempt", { n: r.attempts })}</span> : null}
            {r.dependsOn.length > 0 && r.state === "waiting_dependency" ? <span className="text-xs text-nx-muted">{t("bridge.timeline.waitsFor", { n: r.dependsOn.length })}</span> : null}
            {r.errorCode ? <Ltr className="text-xs text-nx-danger">{r.errorCode}</Ltr> : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
