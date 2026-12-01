import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Select } from "@/components/ui/Field";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { usePullRequests } from "../backend/api/teamQueries";
import { PrDialog } from "./PrDialog";
import { PrTable } from "./PrTable";

const STATUSES = ["open", "approved", "changes_requested", "merged", "closed", "conflict"];

export function PrsPage() {
  const { t } = useTranslation();
  const [status, setStatus] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const prs = usePullRequests(null, status || null);
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header>
        <h1 className="text-2xl font-semibold">{t("prs.title")}</h1>
        <p className="mt-1 text-sm text-nx-muted">{t("prs.subtitle")}</p>
      </header>
      <Select aria-label={t("prs.filter")} value={status} onChange={(e) => setStatus(e.target.value)} className="max-w-56">
        <option value="">{t("prs.allStatuses")}</option>
        {STATUSES.map((s) => <option key={s} value={s}>{t(`prs.status.${s}`)}</option>)}
      </Select>
      {prs.isPending ? <LoadingRows /> : prs.isError ? <ErrorState message={t("errors.generic")} onRetry={() => void prs.refetch()} /> : prs.data.length === 0 ? (
        <EmptyState title={t("prs.emptyTitle")} description={t("prs.emptyHelp")} />
      ) : <PrTable prs={prs.data} onOpen={setOpen} showMission />}
      {open ? <PrDialog id={open} onClose={() => setOpen(null)} /> : null}
    </div>
  );
}
