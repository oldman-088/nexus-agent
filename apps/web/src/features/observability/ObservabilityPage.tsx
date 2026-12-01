import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Select } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { PageHeader } from "@/components/ui/Page";
import { ErrorState, LoadingRows } from "@/components/ui/States";
import { formatDuration, formatNumber } from "@/lib/format";
import { MetricsSchema, usePlatform } from "../backend/api/platformQueries";
import { Bars } from "./Bars";

function Tile({ label, value, testId }: { label: string; value: string; testId: string }) {
  return (
    <div className="rounded-nx-lg border border-nx-border bg-nx-surface p-4">
      <p className="text-xs text-nx-muted">{label}</p>
      <p className="mt-1 text-2xl font-semibold" data-testid={testId}>{value}</p>
    </div>
  );
}

export function ObservabilityPage() {
  const { t, i18n } = useTranslation();
  const [days, setDays] = useState(7);
  const query = usePlatform(`/metrics?days=${days}`, MetricsSchema, true, 15_000);
  const ms = (v: number | null): string => (v === null ? "—" : formatDuration(v));
  const m = query.data;
  const day = new Intl.DateTimeFormat(i18n.language, { month: "short", day: "numeric", timeZone: "UTC" });
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <PageHeader title={t("metrics.title")} subtitle={t("metrics.subtitle")} actions={
        <div className="w-44">
          <Select aria-label={t("metrics.period")} value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[1, 7, 30, 90].map((d) => <option key={d} value={d}>{t("metrics.days", { n: d })}</option>)}
          </Select>
        </div>
      } />
      {query.isPending ? <LoadingRows /> : query.isError || !m ? <ErrorState message={t("errors.generic")} onRetry={() => void query.refetch()} /> : (
        <>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            <Tile label={t("metrics.runs")} value={formatNumber(m.runs.total)} testId="metric-runs" />
            <Tile label={t("metrics.success")} value={m.runs.success_rate === null ? "—" : new Intl.NumberFormat(i18n.language, { style: "percent" }).format(m.runs.success_rate)} testId="metric-success" />
            <Tile label={t("metrics.duration")} value={ms(m.runs.duration_ms.p50)} testId="metric-duration" />
            <Tile label={t("metrics.waiting")} value={ms(m.waiting_for_user_ms.total)} testId="metric-waiting" />
            <Tile label={t("metrics.queue")} value={formatNumber(m.queue_depth)} testId="metric-queue" />
            <Tile label={t("metrics.approvals")} value={formatNumber(m.pending_approvals)} testId="metric-approvals" />
          </div>
          {m.truncated ? <p role="status" className="text-sm text-nx-warning">{t("metrics.truncated")}</p> : null}
          <Card aria-labelledby="per-day">
            <CardHeader id="per-day" title={t("metrics.perDay")} />
            <CardBody><Bars label={t("metrics.perDay")} bars={m.runs.per_day.slice(-14).map((d) => ({ key: d.day, label: day.format(new Date(`${d.day}T00:00:00Z`)), value: d.runs, text: formatNumber(d.runs) }))} /></CardBody>
          </Card>
          <Card aria-labelledby="tools">
            <CardHeader id="tools" title={t("metrics.tools")} />
            <CardBody className="flex flex-col gap-4">
              {m.tools.length === 0 ? <p className="text-sm text-nx-muted">{t("metrics.none")}</p> : (
                <>
                  <Bars label={t("metrics.toolAverage")} bars={m.tools.map((x) => ({ key: x.tool, label: x.tool, value: x.average ?? 0, text: ms(x.average) }))} />
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm" data-testid="tool-table">
                      <thead className="text-xs text-nx-muted"><tr>{["tool", "calls", "failed", "p95"].map((c) => <th key={c} scope="col" className="p-2 text-start font-medium">{t(`metrics.col.${c}`)}</th>)}</tr></thead>
                      <tbody>{m.tools.map((x) => <tr key={x.tool} className="border-t border-nx-border"><td className="p-2"><Ltr>{x.tool}</Ltr></td><td className="p-2">{formatNumber(x.count)}</td><td className="p-2">{formatNumber(x.failed)}</td><td className="p-2">{ms(x.p95)}</td></tr>)}</tbody>
                    </table>
                  </div>
                </>
              )}
            </CardBody>
          </Card>
          <Card aria-labelledby="conns">
            <CardHeader id="conns" title={t("metrics.connections")} description={t("metrics.usageNote")} />
            <CardBody>
              {m.connections.length === 0 ? <p className="text-sm text-nx-muted">{t("metrics.none")}</p> : (
                <div className="overflow-x-auto">
                  <table className="w-full text-sm" data-testid="connection-table">
                    <thead className="text-xs text-nx-muted"><tr>{["connection", "calls", "p50", "p95", "tokens"].map((c) => <th key={c} scope="col" className="p-2 text-start font-medium">{t(`metrics.col.${c}`)}</th>)}</tr></thead>
                    <tbody>{m.connections.map((c) => <tr key={c.connection_id} className="border-t border-nx-border"><td className="p-2" dir="auto">{c.name}</td><td className="p-2">{formatNumber(c.latency_ms.count)}</td><td className="p-2">{ms(c.latency_ms.p50)}</td><td className="p-2">{ms(c.latency_ms.p95)}</td><td className="p-2">{c.usage ? <Ltr>{Object.entries(c.usage).map(([k, v]) => `${k}=${v}`).join(" ")}</Ltr> : t("metrics.notReported")}</td></tr>)}</tbody>
                  </table>
                </div>
              )}
            </CardBody>
          </Card>
        </>
      )}
    </div>
  );
}
