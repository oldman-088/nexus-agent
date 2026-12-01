import { Send } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { useAgents } from "../backend/api/queries";
import type { Approval } from "../backend/api/schemas";
import { useMissionAction, useSendDirective } from "../backend/api/teamQueries";
import type { Mission } from "../backend/api/teamSchemas";
import { useSession } from "../backend/store/session";
import { ApprovalActions } from "../chat/components/ApprovalActions";
import { EmergencyStop } from "../safety/EmergencyStop";

function summary(a: Approval): string {
  const i = a.input as Record<string, unknown>;
  if (a.tool === "merge_pr") return `PR #${String(i.pr)} — ${String(i.title ?? "")}`;
  if (a.tool === "review_verdict") return `PR #${String(i.pr)} — ${String(i.title ?? "")}`;
  return JSON.stringify(a.input).slice(0, 80);
}

/** Docked console: directives to the crew, inline approvals, and the global emergency stop. */
export function CommanderConsole({ mission, pending }: { mission: Mission; pending: Approval[] }) {
  const { t } = useTranslation();
  const send = useSendDirective(mission.id);
  const act = useMissionAction(mission.id);
  const agents = useAgents().data ?? [];
  const canWrite = useSession((s) => s.can("missions:write"));
  const [text, setText] = useState("");
  const name = (id: string): string => agents.find((a) => a.id === id)?.name ?? id;
  return (
    <section aria-label={t("bridge.console")} className="flex flex-col gap-3 border-t border-nx-border bg-nx-surface/90 p-4 backdrop-blur" data-testid="console">
      {mission.status === "awaiting_plan_approval" && canWrite ? (
        <div className="flex flex-wrap items-center gap-3 rounded-nx-md border border-nx-warning bg-nx-warning-bg px-3 py-2 text-sm text-nx-warning" data-testid="console-plan">
          <span className="min-w-0 flex-1 font-semibold">{t("missions.planNeedsApproval", { revision: mission.plan_revision })}</span>
          <Button size="sm" variant="primary" onClick={() => act.mutate({ action: "approve-plan" })} disabled={act.isPending} data-testid="console-plan-approve">{t("missions.approvePlan")}</Button>
          <Button size="sm" variant="danger" onClick={() => act.mutate({ action: "reject-plan", reason: "" })} disabled={act.isPending}>{t("missions.rejectPlan")}</Button>
        </div>
      ) : null}
      {pending.length > 0 ? (
        <ul className="flex flex-col gap-2" data-testid="console-approvals">
          {pending.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-3 rounded-nx-md border border-nx-warning bg-nx-warning-bg px-3 py-2 text-sm text-nx-warning">
              <span className="font-semibold">{name(a.agent_id)}</span>
              <Ltr mono={false}>{a.tool}</Ltr>
              <span className="min-w-0 flex-1 truncate" dir="auto">{summary(a)}</span>
              <ApprovalActions approvalId={a.id} compact />
            </li>
          ))}
        </ul>
      ) : null}
      <div className="flex flex-wrap items-center gap-2">
        {canWrite ? (
          <form className="flex min-w-64 flex-1 items-center gap-2" onSubmit={(e) => { e.preventDefault(); const v = text.trim(); if (v) send.mutate(v, { onSuccess: () => { setText(""); toast("success", t("bridge.directiveSent")); } }); }}>
            <Input aria-label={t("bridge.directive")} placeholder={t("bridge.directive")} value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} dir="auto" data-testid="directive" />
            <Button type="submit" variant="primary" disabled={!text.trim() || send.isPending} data-testid="directive-send"><Send className="size-4 nx-flip-rtl" aria-hidden="true" />{t("bridge.send")}</Button>
          </form>
        ) : <span className="flex-1 text-sm text-nx-muted">{t("missions.readOnly")}</span>}
        <EmergencyStop />
      </div>
    </section>
  );
}
