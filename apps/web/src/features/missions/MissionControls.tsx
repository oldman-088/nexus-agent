import { Ban, Pause, Play } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Field, Input, Textarea } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { ApiError } from "../backend/api/client";
import { useExportMission, useMissionAction } from "../backend/api/teamQueries";
import type { Mission, Schedule } from "../backend/api/teamSchemas";
import { useSession } from "../backend/store/session";

/** What the owner can do with a mission right now: answer a question, approve a plan, pause, resume, cancel. */
export function MissionControls({ mission, schedule }: { mission: Mission; schedule?: Schedule | null }) {
  const { t } = useTranslation();
  const act = useMissionAction(mission.id);
  const canWrite = useSession((s) => s.can("missions:write"));
  const [answer, setAnswer] = useState("");
  const [reason, setReason] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  const exporter = useExportMission(mission.id);
  const left = mission.import?.excluded ?? [];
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
          {schedule ? (
            <div className="flex flex-col gap-2 rounded-nx-md border border-nx-border bg-nx-surface p-3 text-nx-fg" data-testid="schedule">
              <p className="text-sm font-semibold">{t("missions.scheduleTitle", { mode: t(`missions.modes.${schedule.mode}`), count: schedule.concurrency })}</p>
              <ol className="list-decimal ps-5 text-xs">
                {schedule.rounds.map((r, i) => (
                  <li key={i}>{t(r.waiting ? "missions.roundWaits" : "missions.roundStarts")}: {r.together.map((x) => x.title).join(", ")}</li>
                ))}
              </ol>
              {schedule.warnings.map((w) => <p key={w} role="alert" className="text-xs text-nx-warning">{t(`missions.warning.${w}`, { safe: schedule.safe_concurrency, workers: schedule.workers, defaultValue: w })}</p>)}
            </div>
          ) : null}
          {left.length > 0 ? (
            <div className="flex flex-col gap-2 rounded-nx-md border border-nx-border bg-nx-surface p-3 text-nx-fg" data-testid="excluded-files">
              <p className="text-sm font-semibold">{t("missions.excludedTitle", { count: left.length })}</p>
              <ul className="max-h-40 list-disc overflow-auto ps-5 text-xs">
                {left.map((f) => (
                  <li key={f.path}><Ltr>{f.path}</Ltr> — {f.reason}</li>
                ))}
              </ul>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={acknowledged} onChange={(e) => setAcknowledged(e.target.checked)} data-testid="excluded-ack" />
                {t("missions.excludedAck")}
              </label>
            </div>
          ) : null}
          <div className="flex flex-wrap items-end gap-2">
            <Button variant="primary" onClick={() => run({ action: "approve-plan", acknowledge: left.length > 0 })} disabled={act.isPending || (left.length > 0 && !acknowledged)} data-testid="approve-plan">{t("missions.approvePlan")}</Button>
            <div className="min-w-48 flex-1"><Input aria-label={t("missions.rejectReason")} placeholder={t("missions.rejectReason")} value={reason} onChange={(e) => setReason(e.target.value)} dir="auto" /></div>
            <Button variant="danger" onClick={() => run({ action: "reject-plan", reason })} disabled={act.isPending} data-testid="reject-plan">{t("missions.rejectPlan")}</Button>
          </div>
        </section>
      ) : null}

      {mission.status === "paused" ? (
        <div role="status" className="flex flex-col gap-2 text-sm text-nx-warning" data-testid="pause-reason">
          <p>{t(`missions.pauseReason.${mission.pause_reason ?? "owner"}`, { defaultValue: t("missions.pauseReason.owner") })}</p>
          {mission.integration_failure ? <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded-nx-md border border-nx-border bg-nx-surface p-2 text-xs text-nx-fg" dir="ltr" data-testid="integration-failure">{mission.integration_failure.report}</pre> : null}
        </div>
      ) : null}
      {mission.error ? <p role="alert" className="rounded-nx-md border border-nx-danger bg-nx-danger-bg px-3 py-2 text-sm text-nx-danger"><Ltr>{mission.error.code}</Ltr> — {mission.error.message}</p> : null}

      {mission.status === "completed" && mission.import ? (
        <section className="flex flex-col gap-2 rounded-nx-md border border-nx-border p-3" data-testid="export-box">
          {mission.exported ? (
            <p className="text-sm" role="status">{t("missions.exported", { where: mission.exported.branch ?? mission.exported.location })}</p>
          ) : (
            <div>
              <Button variant="primary" onClick={() => exporter.mutate(undefined, { onError: (e) => toast("danger", e instanceof ApiError ? e.message : t("errors.generic")) })} disabled={exporter.isPending} data-testid="export-mission">{t("missions.export")}</Button>
              <p className="mt-1 text-xs text-nx-muted">{t("missions.exportHelp")}</p>
            </div>
          )}
        </section>
      ) : null}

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
