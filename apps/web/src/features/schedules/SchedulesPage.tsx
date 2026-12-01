import { Trash2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { PageHeader } from "@/components/ui/Page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { formatDateTime } from "@/lib/format";
import { ScheduleSchema, usePlatform, usePlatformAction } from "../backend/api/platformQueries";
import { useSession } from "../backend/store/session";
import { Calendar } from "./Calendar";
import { ScheduleForm } from "./ScheduleForm";

export function SchedulesPage() {
  const { t } = useTranslation();
  const schedules = usePlatform("/schedules", z.object({ schedules: z.array(ScheduleSchema) }), true, 10_000);
  const act = usePlatformAction();
  const canWrite = useSession((s) => s.can("workflows:write"));
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <PageHeader title={t("schedules.title")} subtitle={t("schedules.subtitle")} />
      {schedules.isPending ? <LoadingRows /> : schedules.isError ? <ErrorState message={t("errors.generic")} onRetry={() => void schedules.refetch()} /> : schedules.data.schedules.length === 0 ? (
        <EmptyState title={t("schedules.emptyTitle")} description={t("schedules.emptyHelp")} />
      ) : (
        <ul className="flex flex-col gap-2" data-testid="schedule-list">
          {schedules.data.schedules.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center gap-3 rounded-nx-lg border border-nx-border bg-nx-surface p-3 text-sm">
              <strong dir="auto">{s.name}</strong>
              <Badge tone="info">{t(`schedules.kinds.${s.kind}`)}</Badge>
              {s.kind === "cron" ? <Ltr>{`${s.cron} (${s.timezone})`}</Ltr> : null}
              <Badge tone={s.enabled ? "success" : "neutral"}>{s.enabled ? t("schedules.active") : t("schedules.inactive")}</Badge>
              <span className="text-nx-muted">{t("schedules.runCount", { n: s.run_count })}</span>
              <span className="text-nx-muted">{s.next_run_at ? t("schedules.nextRun", { date: formatDateTime(s.next_run_at) }) : "—"}</span>
              <span className="flex-1" />
              {canWrite ? (
                <>
                  <Button size="sm" onClick={() => act.mutate({ path: `/schedules/${s.id}/toggle` })}>{s.enabled ? t("schedules.pause") : t("schedules.resume")}</Button>
                  <Button size="sm" variant="ghost" aria-label={t("schedules.deleteNamed", { name: s.name })} onClick={() => window.confirm(t("schedules.deleteConfirm", { name: s.name })) && act.mutate({ path: `/schedules/${s.id}`, method: "DELETE" })}><Trash2 className="size-3.5" aria-hidden="true" /></Button>
                </>
              ) : null}
            </li>
          ))}
        </ul>
      )}
      <Calendar />
      {canWrite ? (
        <Card aria-labelledby="new-schedule">
          <CardHeader id="new-schedule" title={t("schedules.new")} description={t("schedules.missed")} />
          <CardBody><ScheduleForm /></CardBody>
        </Card>
      ) : null}
    </div>
  );
}
