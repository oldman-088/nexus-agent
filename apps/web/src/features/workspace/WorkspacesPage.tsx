import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Card, CardBody } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { formatRelative } from "@/lib/format";
import { useAgents } from "../backend/api/queries";
import { RunStatus } from "../backend/api/schemas";
import { RUN_TONE } from "../runs/RunsPage";
import { useSandboxStatus, useWorkspaces } from "./api";

export function WorkspacesPage() {
  const { t } = useTranslation();
  const list = useWorkspaces();
  const agents = useAgents().data ?? [];
  const sandbox = useSandboxStatus().data;
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">{t("workspace.title")}</h1>
        <p className="mt-1 text-sm text-nx-muted">{t("workspace.subtitle")}</p>
      </header>
      {sandbox && !sandbox.available ? <p role="alert" className="text-sm text-nx-warning">{t("workspace.unavailable", { reason: sandbox.reason })}</p> : null}
      {list.isPending ? (
        <LoadingRows />
      ) : list.isError ? (
        <ErrorState message={t("errors.generic")} onRetry={() => void list.refetch()} />
      ) : list.data.length === 0 ? (
        <EmptyState title={t("workspace.emptyTitle")} description={t("workspace.emptyHelp")} />
      ) : (
        <ul className="flex flex-col gap-2" data-testid="workspace-list">
          {list.data.map((w) => {
            const status = RunStatus.parse(w.status);
            return (
              <li key={w.run_id}>
                <Card>
                  <CardBody className="flex flex-wrap items-center gap-3">
                    <Link to={`/workspaces/${w.run_id}`} className="min-w-0 flex-1 truncate text-nx-accent hover:underline" dir="auto">{w.input || w.run_id}</Link>
                    <span className="text-sm text-nx-muted">{agents.find((a) => a.id === w.agent_id)?.name ?? t("runs.workflowRun")}</span>
                    <Badge tone={RUN_TONE[status]}>{t(`runStatus.${status}`)}</Badge>
                    <span className="text-xs text-nx-muted">{formatRelative(w.updated_at)}</span>
                    <Ltr className="w-full text-nx-muted">{w.run_id}</Ltr>
                  </CardBody>
                </Card>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
