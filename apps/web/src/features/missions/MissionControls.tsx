import { Ban, Pause, Play } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Field, Input, Textarea } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { ApiError } from "../backend/api/client";
import { useMissionAction } from "../backend/api/teamQueries";
import type { Mission } from "../backend/api/teamSchemas";
import { useSession } from "../backend/store/session";

/** What the owner can do with a mission right now: answer a question, approve a plan, pause, resume, cancel. */
export function MissionControls({ mission }: { mission: Mission }) {
  const { t } = useTranslation();
  const act = useMissionAction(mission.id);
  const canWrite = useSession((s) => s.can("missions:write"));
  const [answer, setAnswer] = useState("");
  const [reason, setReason] = useState("");
  const run = (v: Parameters<typeof act.mutate>[0]): void => act.mutate(v, { onError: (e) => toast("danger", e instanceof ApiError ? t(`missions.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic")) });
  if (!canWrite) return <p className="text-sm text-nx-muted">{t("missions.readOnly")}</p>;
  const finished = ["completed", "completed_with_warnings", "failed", "cancelled"].includes(mission.status);

  return (
    <div className="flex flex-col gap-4">
      {mission.status === "awaiting_clarification" ? (
        <section role="alert" className="flex flex-col gap-3 rounded-nx-md border border-nx-warning bg-nx-warning-bg p-4 text-nx-warning" data-testid="clarification">
          <p className="font-semibold">{t("missions.clarificationTitle")}</p>
          <p dir="auto">{mission.clarification}</p>
          <Field label={t("missions.yourAnswer")}>{(id) => <Textarea id={id} rows={2} dir="auto" value={answer} onChange={(e) => setAnswer(e.target.value)} data-testid="clarification-answer" />}</Field>
          <div><Button variant="primary" disabled={!answer.trim() || act.isPending} onClick={() => run({ action: "answer", answer })} data-testid="clarification-send">{t("missions.sendAnswer")}</Button></div>
        </section>
      ) : null}

      {mission.status === "awaiting_plan_approval" ? (
        <section className="flex flex-col gap-3 rounded-nx-md border border-nx-warning bg-nx-warning-bg p-4 text-nx-warning" data-testid="plan-approval">
          <p className="font-semibold">{t("missions.planNeedsApproval", { revision: mission.plan_revision })}</p>
          {mission.plan_warnings.length > 0 ? (
            <ul className="list-disc ps-5 text-sm" role="alert" data-testid="plan-warnings">
              {mission.plan_warnings.map((w) => <li key={w}>{t(`missions.warning.${w}`, { defaultValue: w })}</li>)}
            </ul>
          ) : null}
          <div className="flex flex-wrap items-end gap-2">
            <Button variant="primary" onClick={() => run({ action: "approve-plan" })} disabled={act.isPending} data-testid="approve-plan">{t("missions.approvePlan")}</Button>
            <div className="min-w-48 flex-1"><Input aria-label={t("missions.rejectReason")} placeholder={t("missions.rejectReason")} value={reason} onChange={(e) => setReason(e.target.value)} dir="auto" /></div>
            <Button variant="danger" onClick={() => run({ action: "reject-plan", reason })} disabled={act.isPending} data-testid="reject-plan">{t("missions.rejectPlan")}</Button>
          </div>
        </section>
      ) : null}

      {mission.status === "paused" ? (
        <p role="status" className="text-sm text-nx-warning">{t(`missions.pauseReason.${mission.pause_reason ?? "owner"}`, { defaultValue: t("missions.pauseReason.owner") })}</p>
      ) : null}
      {mission.error ? <p role="alert" className="rounded-nx-md border border-nx-danger bg-nx-danger-bg px-3 py-2 text-sm text-nx-danger"><Ltr>{mission.error.code}</Ltr> — {mission.error.message}</p> : null}

      {!finished ? (
        <div className="flex flex-wrap gap-2">
          {["running", "running_with_blocked_tasks", "recovering", "planning"].includes(mission.status) ? <Button onClick={() => run({ action: "pause" })} data-testid="pause-mission"><Pause className="size-4" aria-hidden="true" />{t("missions.pause")}</Button> : null}
          {mission.status === "paused" ? <Button variant="primary" onClick={() => run({ action: "resume" })} data-testid="resume-mission"><Play className="size-4 nx-flip-rtl" aria-hidden="true" />{t("missions.resume")}</Button> : null}
          <Button variant="danger" onClick={() => window.confirm(t("missions.cancelConfirm")) && run({ action: "cancel" })} data-testid="cancel-mission"><Ban className="size-4" aria-hidden="true" />{t("missions.cancel")}</Button>
        </div>
      ) : null}
    </div>
  );
}
