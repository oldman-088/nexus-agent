import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Card, CardBody } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { formatRelative } from "@/lib/format";
import { useAgents, useApprovals } from "../backend/api/queries";
import { ApprovalActions } from "../chat/components/ApprovalActions";

export function ApprovalsPage() {
  const { t } = useTranslation();
  const pending = useApprovals("pending");
  const decided = useApprovals("approved");
  const rejected = useApprovals("rejected");
  const agents = useAgents();
  // workflow approvals belong to a run, not to an agent
  const nameOf = (id: string): string => (id ? (agents.data?.find((a) => a.id === id)?.name ?? id) : t("runs.workflowRun"));
  const history = [...(decided.data ?? []), ...(rejected.data ?? [])].sort((a, b) => (b.decided_at ?? 0) - (a.decided_at ?? 0)).slice(0, 20);

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">{t("approvals.title")}</h1>
        <p className="mt-1 text-sm text-nx-muted">{t("approvals.subtitle")}</p>
      </header>
      {pending.isPending ? (
        <LoadingRows />
      ) : pending.isError ? (
        <ErrorState message={t("errors.generic")} onRetry={() => void pending.refetch()} />
      ) : pending.data.length === 0 ? (
        <EmptyState title={t("approvals.emptyTitle")} description={t("approvals.emptyHelp")} />
      ) : (
        <ul className="flex flex-col gap-3" data-testid="approval-list">
          {pending.data.map((a) => (
            <li key={a.id}>
              <Card>
                <CardBody className="flex flex-col gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="warning">{t("approvals.pending")}</Badge>
                    <strong>{nameOf(a.agent_id)}</strong>
                    <span className="text-sm text-nx-muted">{t("approvals.wantsToUse")}</span>
                    <Ltr>{a.tool}</Ltr>
                    <span className="ms-auto text-xs text-nx-muted">{formatRelative(a.requested_at)}</span>
                  </div>
                  <pre dir="ltr" className="overflow-auto whitespace-pre-wrap rounded-nx-sm bg-nx-surface-2 p-2 font-mono text-xs">{JSON.stringify(a.input, null, 2)}</pre>
                  <ApprovalActions approvalId={a.id} />
                  <Link to={`/runs/${a.run_id}`} className="text-xs text-nx-accent underline">
                    {t("approvals.viewRun")}
                  </Link>
                </CardBody>
              </Card>
            </li>
          ))}
        </ul>
      )}
      {history.length > 0 ? (
        <section aria-labelledby="hist">
          <h2 id="hist" className="mb-2 text-sm font-semibold">{t("approvals.history")}</h2>
          <ul className="flex flex-col gap-1 text-sm">
            {history.map((a) => (
              <li key={a.id} className="flex flex-wrap items-center gap-2">
                <Badge tone={a.status === "approved" ? "success" : "danger"}>{t(`approvals.status.${a.status}`)}</Badge>
                <Ltr>{a.tool}</Ltr>
                <span className="text-nx-muted">{nameOf(a.agent_id)} · {formatRelative(a.decided_at)}</span>
                {a.reason ? <span className="text-nx-muted">— {a.reason}</span> : null}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
