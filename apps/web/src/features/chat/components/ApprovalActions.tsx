import { Check, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { useDecide } from "../../backend/api/queries";
import { useSession } from "../../backend/store/session";

/** Approve or reject a tool call. Shown inside the conversation and in the Approvals inbox. */
export function ApprovalActions({ approvalId, compact = false }: { approvalId: string; compact?: boolean }) {
  const { t } = useTranslation();
  const decide = useDecide();
  const allowed = useSession((s) => s.can("approvals:decide"));
  const [reason, setReason] = useState("");
  if (!allowed) return <p className="text-xs text-nx-muted">{t("approvals.noPermission")}</p>;
  const go = (approve: boolean): void => decide.mutate({ id: approvalId, approve, reason }, { onError: () => toast("danger", t("errors.generic")) });
  return (
    <div className="flex flex-col gap-2" role="group" aria-label={t("approvals.decision")}>
      {!compact ? <Input aria-label={t("approvals.reason")} placeholder={t("approvals.reason")} value={reason} onChange={(e) => setReason(e.target.value)} maxLength={500} /> : null}
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="primary" onClick={() => go(true)} disabled={decide.isPending} data-testid="approve">
          <Check className="size-4" aria-hidden="true" />
          {t("approvals.approve")}
        </Button>
        <Button size="sm" variant="danger" onClick={() => go(false)} disabled={decide.isPending} data-testid="reject">
          <X className="size-4" aria-hidden="true" />
          {t("approvals.reject")}
        </Button>
      </div>
    </div>
  );
}
