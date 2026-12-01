import { Activity, Bot, Cable, CheckCheck, GitPullRequest, Rocket } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { ErrorState, LoadingRows } from "@/components/ui/States";
import { formatNumber } from "@/lib/format";
import { Onboarding } from "../onboarding/Tour";
import { useDashboard } from "../backend/api/queries";

function Kpi({ icon, label, value, to }: { icon: ReactNode; label: string; value: number; to: string }) {
  return (
    <Link to={to} className="block rounded-nx-lg focus-visible:outline-2">
      <Card className="h-full transition-colors hover:bg-nx-surface-2">
        <CardBody className="flex items-center gap-4">
          <span className="grid size-10 place-items-center rounded-nx-md bg-nx-surface-3 text-nx-accent" aria-hidden="true">{icon}</span>
          <div>
            <p className="text-2xl font-semibold" data-testid={`kpi-${to.slice(1)}`}>{formatNumber(value)}</p>
            <p className="text-sm text-nx-muted">{label}</p>
          </div>
        </CardBody>
      </Card>
    </Link>
  );
}

/** Command Center: real counts only. Nothing is shown that the backend did not report. */
export function DashboardPage() {
  const { t } = useTranslation();
  const d = useDashboard();
  if (d.isPending) return <LoadingRows />;
  if (d.isError) return <ErrorState message={t("errors.generic")} onRetry={() => void d.refetch()} />;
  const s = d.data;
  const statuses = Object.entries(s.runs_by_status);

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">{t("dashboard.title")}</h1>
        <p className="mt-1 text-sm text-nx-muted">{t("dashboard.subtitle")}</p>
      </header>
      <Onboarding />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Kpi icon={<Bot className="size-5" />} label={t("dashboard.agents")} value={s.agents} to="/agents" />
        <Kpi icon={<Cable className="size-5" />} label={t("dashboard.connections")} value={s.connections} to="/connections" />
        <Kpi icon={<Activity className="size-5" />} label={t("dashboard.runs")} value={s.runs_total} to="/runs" />
        <Kpi icon={<CheckCheck className="size-5" />} label={t("dashboard.approvals")} value={s.pending_approvals} to="/approvals" />
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <Kpi icon={<Rocket className="size-5" />} label={t("dashboard.missions")} value={s.missions_total} to="/missions" />
        <Kpi icon={<GitPullRequest className="size-5" />} label={t("dashboard.prsMerged")} value={s.pull_requests_merged} to="/pull-requests" />
      </div>
      {s.connections === 0 || s.agents === 0 ? (
        <Card aria-labelledby="start">
          <CardHeader id="start" title={t("dashboard.startTitle")} description={t("dashboard.startHelp")} />
          <CardBody className="flex flex-wrap gap-2">
            {s.connections === 0 ? <Link to="/connections"><Button variant="primary">{t("dashboard.addConnection")}</Button></Link> : null}
            {s.agents === 0 ? <Link to="/agents/new"><Button variant={s.connections === 0 ? "secondary" : "primary"}>{t("dashboard.createAgent")}</Button></Link> : null}
          </CardBody>
        </Card>
      ) : null}
      <Card aria-labelledby="by-status">
        <CardHeader id="by-status" title={t("dashboard.runsByStatus")} />
        <CardBody>
          {statuses.length === 0 ? (
            <p className="text-sm text-nx-muted">{t("dashboard.noRuns")}</p>
          ) : (
            <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
              {statuses.map(([k, n]) => (
                <li key={k} className="flex items-center justify-between rounded-nx-md bg-nx-surface-2 px-3 py-2 text-sm">
                  <span>{t(`runStatus.${k}`, { defaultValue: k })}</span>
                  <strong>{formatNumber(n)}</strong>
                </li>
              ))}
            </ul>
          )}
        </CardBody>
      </Card>
    </div>
  );
}
