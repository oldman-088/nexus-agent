import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { PageHeader } from "@/components/ui/Page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { formatDateTime } from "@/lib/format";
import { useAudit } from "../backend/api/queries";
import { useSession } from "../backend/store/session";

export function AuditPage() {
  const { t } = useTranslation();
  const allowed = useSession((s) => s.can("audit:read"));
  const audit = useAudit();
  const [filter, setFilter] = useState("");
  const loaded = audit.data?.pages.flatMap((p) => p.entries) ?? [];
  const rows = loaded.filter((e) => `${e.action} ${e.target_type} ${e.target_id}`.toLowerCase().includes(filter.toLowerCase()));
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <PageHeader title={t("audit.title")} subtitle={t("audit.subtitle")} />
      {!allowed ? <p className="text-sm text-nx-muted">{t("audit.forbidden")}</p> : audit.isPending ? <LoadingRows /> : audit.isError ? <ErrorState message={t("errors.generic")} onRetry={() => void audit.refetch()} /> : (
        <>
          <Input aria-label={t("audit.filter")} placeholder={t("audit.filter")} dir="ltr" className="max-w-80" value={filter} onChange={(e) => setFilter(e.target.value)} data-testid="audit-filter" />
          {rows.length === 0 ? <EmptyState title={t("audit.empty")} /> : (
            <div tabIndex={0} className="overflow-x-auto rounded-nx-lg border border-nx-border bg-nx-surface">
              <table className="w-full text-sm" data-testid="audit-table">
                <thead className="text-xs text-nx-muted"><tr>{["when", "action", "target", "actor", "details"].map((c) => <th key={c} scope="col" className="p-2 text-start font-medium">{t(`audit.col.${c}`)}</th>)}</tr></thead>
                <tbody>
                  {rows.map((e) => (
                    <tr key={e.id} className="border-t border-nx-border align-top">
                      <td className="p-2 text-nx-muted">{formatDateTime(e.created_at)}</td>
                      <td className="p-2"><Ltr>{e.action}</Ltr></td>
                      <td className="p-2"><Ltr>{`${e.target_type} ${e.target_id}`.trim() || "—"}</Ltr></td>
                      <td className="p-2"><Ltr>{e.actor_user_id ?? e.actor_agent_id ?? "—"}</Ltr></td>
                      <td className="p-2"><Ltr>{Object.keys(e.details).length ? JSON.stringify(e.details) : "—"}</Ltr></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="flex flex-wrap items-center gap-3 text-xs text-nx-muted" data-testid="audit-more">
            <span>{t(audit.hasNextPage ? "audit.partial" : "audit.all", { count: loaded.length })}</span>
            {audit.hasNextPage ? (
              <Button variant="secondary" disabled={audit.isFetchingNextPage} onClick={() => void audit.fetchNextPage()} data-testid="audit-load-more">
                {t("audit.more")}
              </Button>
            ) : null}
          </div>
        </>
      )}
    </div>
  );
}
