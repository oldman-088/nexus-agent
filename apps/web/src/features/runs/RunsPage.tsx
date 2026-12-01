import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Select } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { formatDuration, formatRelative } from "@/lib/format";
import { useAgents, useRuns } from "../backend/api/queries";
import type { RunStatusT } from "../backend/api/schemas";

export const RUN_TONE: Record<RunStatusT, Tone> = { queued: "neutral", running: "info", waiting_approval: "warning", paused: "warning", completed: "success", failed: "danger", cancelled: "neutral" };
const STATUSES: RunStatusT[] = ["queued", "running", "waiting_approval", "paused", "completed", "failed", "cancelled"];

export function RunsPage() {
  const { t } = useTranslation();
  const [agent, setAgent] = useState("");
  const [status, setStatus] = useState("");
  const agents = useAgents();
  const runs = useRuns(agent || null, status || null);
  const nameOf = (id: string | null): string => (id ? (agents.data?.find((a) => a.id === id)?.name ?? id) : t("runs.workflowRun"));

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">{t("runs.title")}</h1>
        <p className="mt-1 text-sm text-nx-muted">{t("runs.subtitle")}</p>
      </header>
      <div className="flex flex-wrap gap-3">
        <Select aria-label={t("runs.filterAgent")} value={agent} onChange={(e) => setAgent(e.target.value)} className="max-w-56">
          <option value="">{t("runs.allAgents")}</option>
          {(agents.data ?? []).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select>
        <Select aria-label={t("runs.filterStatus")} value={status} onChange={(e) => setStatus(e.target.value)} className="max-w-56">
          <option value="">{t("runs.allStatuses")}</option>
          {STATUSES.map((s) => <option key={s} value={s}>{t(`runStatus.${s}`)}</option>)}
        </Select>
      </div>
      {runs.isPending ? (
        <LoadingRows />
      ) : runs.isError ? (
        <ErrorState message={t("errors.generic")} onRetry={() => void runs.refetch()} />
      ) : runs.data.length === 0 ? (
        <EmptyState title={t("runs.emptyTitle")} description={t("runs.emptyHelp")} />
      ) : (
        <div className="overflow-x-auto rounded-nx-lg border border-nx-border bg-nx-surface">
          <table className="w-full text-sm" data-testid="run-table">
            <thead className="text-xs text-nx-muted">
              <tr>
                <th scope="col" className="p-3 text-start font-medium">{t("runs.colRun")}</th>
                <th scope="col" className="p-3 text-start font-medium">{t("runs.colAgent")}</th>
                <th scope="col" className="p-3 text-start font-medium">{t("runs.colStatus")}</th>
                <th scope="col" className="p-3 text-start font-medium">{t("runs.colSteps")}</th>
                <th scope="col" className="p-3 text-start font-medium">{t("runs.colDuration")}</th>
                <th scope="col" className="p-3 text-start font-medium">{t("runs.colCreated")}</th>
              </tr>
            </thead>
            <tbody>
              {runs.data.map((r) => (
                <tr key={r.id} className="border-t border-nx-border">
                  <td className="max-w-80 p-3">
                    <Link to={`/runs/${r.id}`} className="block truncate text-nx-accent hover:underline" dir="auto">{r.input || r.id}</Link>
                    <Ltr className="text-nx-muted">{r.id}</Ltr>
                  </td>
                  <td className="p-3">{nameOf(r.agent_id)}</td>
                  <td className="p-3"><Badge tone={RUN_TONE[r.status]}>{t(`runStatus.${r.status}`)}</Badge></td>
                  <td className="p-3">{r.step}</td>
                  <td className="p-3">{r.started_at && r.finished_at ? formatDuration((r.finished_at - r.started_at) * 1000) : "—"}</td>
                  <td className="p-3 text-nx-muted">{formatRelative(r.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
