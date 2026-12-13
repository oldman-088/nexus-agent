import { Loader2, Play, TriangleAlert } from "lucide-react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Ltr } from "@/components/ui/Ltr";
import { Markdown } from "@/components/ui/Markdown";
import { toast } from "@/components/ui/Toast";
import { useRunAction, useRunEvents } from "../../backend/api/queries";
import type { Message, Run } from "../../backend/api/schemas";
import { useSession } from "../../backend/store/session";
import { currentStep, lastWaiting, pauseReason, toolSteps } from "../derive";
import { useLiveStreams } from "../store/streams";
import { ApprovalActions } from "./ApprovalActions";
import { ToolCard } from "./ToolCard";

const ACTIVE = new Set(["queued", "running", "waiting_approval"]);

function Bubble({ role, children, testId }: { role: "user" | "assistant"; children: React.ReactNode; testId: string }) {
  const mine = role === "user";
  return (
    <div className={`flex ${mine ? "justify-end" : "justify-start"}`}>
      <div
        data-testid={testId}
        className={`max-w-[85%] rounded-nx-lg px-4 py-3 ${mine ? "bg-nx-accent text-nx-on-accent" : "border border-nx-border bg-nx-surface"}`}
      >
        {children}
      </div>
    </div>
  );
}

/** One turn: the user's message, the agent's steps (tool cards, approvals), and its answer. */
export function RunBlock({ run, user, answer }: { run: Run; user: Message | undefined; answer: Message | undefined }) {
  const { t } = useTranslation();
  const events = useRunEvents(run.id).data;
  const act = useRunAction();
  const canChat = useSession((s) => s.can("chat:use"));
  const steps = useMemo(() => toolSteps(events ?? []), [events]);
  const liveAll = useLiveStreams((s) => s.messages);
  const live = Object.values(liveAll).filter((m) => m.runId === run.id && m.text.trim());
  const waiting = ACTIVE.has(run.status) ? lastWaiting(events ?? []) : null;
  const paused = run.status === "paused" ? pauseReason(events ?? []) : null;
  const uncertain = paused === "uncertain_submission";

  const resume = (resend: boolean): void => {
    if (resend && !window.confirm(t("chat.resendConfirm"))) return;
    act.mutate({ id: run.id, action: "resume", resend }, { onError: () => toast("danger", t("chat.cannotResume")) });
  };

  const recover = (): void => {
    act.mutate({ id: run.id, action: "resume", recover: true }, { onError: () => toast("danger", t("chat.cannotResume")) });
  };

  return (
    <article className="flex flex-col gap-3" data-testid="run-block" data-run-status={run.status} data-run-id={run.id}>
      <Bubble role="user" testId="user-message">
        <p className="whitespace-pre-wrap text-sm" dir="auto">{user?.content ?? run.input}</p>
      </Bubble>

      {steps.length > 0 ? (
        <ul className="flex flex-col gap-2 ps-4">
          {steps.map((s) => (
            <li key={s.callId}>
              <ToolCard step={s} actions={s.status === "waiting_approval" && s.approvalId ? <ApprovalActions approvalId={s.approvalId} /> : undefined} />
            </li>
          ))}
        </ul>
      ) : null}

      {ACTIVE.has(run.status) && !answer ? (
        <div className="flex flex-col gap-2">
          {run.status === "waiting_approval" ? (
            <p className="flex items-center gap-2 text-sm text-nx-warning" role="status">
              {t("chat.waitingApproval")}
            </p>
          ) : waiting ? (
            <p className="flex items-center gap-2 text-sm text-nx-warning" role="status" data-testid="run-waiting">
              <Loader2 className="size-4 animate-spin" aria-hidden="true" />
              {waiting.reason === "queued" ? t("chat.queued", { position: waiting.position ?? 1 }) : t("chat.waitingForUser")}
              {waiting.reason === "waiting_for_user" ? (
                <Link to="/connections" className="text-nx-accent underline">
                  {t("chat.openLiveBrowser")}
                </Link>
              ) : null}
            </p>
          ) : (
            <p className="flex items-center gap-2 text-sm text-nx-muted" role="status" data-testid="run-working">
              <Loader2 className="size-4 animate-spin" aria-hidden="true" />
              {t("chat.workingStep", { step: currentStep(events ?? []) })}
            </p>
          )}
          {live.map((m) => (
            <Bubble key={m.messageId} role="assistant" testId="assistant-stream">
              <Markdown text={m.text} />
            </Bubble>
          ))}
        </div>
      ) : null}

      {answer ? (
        <Bubble role="assistant" testId="assistant-message">
          <Markdown text={answer.content} />
        </Bubble>
      ) : null}

      {run.status === "paused" ? (
        <div role="alert" className="flex flex-col gap-2 rounded-nx-md border border-nx-warning bg-nx-warning-bg p-3 text-sm text-nx-warning" data-testid="run-paused">
          <p className="flex items-center gap-2 font-medium">
            <TriangleAlert className="size-4" aria-hidden="true" />
            {t("chat.paused")}
          </p>
          <p>{t(`chat.pauseReason.${paused ?? "unknown"}`, { defaultValue: t("chat.pauseReason.unknown") })}</p>
          {canChat ? (
            <div className="flex flex-wrap gap-2">
              {uncertain ? (
                <>
                  <Button size="sm" variant="primary" onClick={recover} data-testid="recover-reply">
                    {t("chat.recoverReply")}
                  </Button>
                  <Button size="sm" variant="ghost" onClick={() => resume(true)} data-testid="resend">
                    {t("chat.sendAgain")}
                  </Button>
                </>
              ) : (
                <Button size="sm" variant="primary" onClick={() => resume(false)} data-testid="resume-run">
                  <Play className="size-4 nx-flip-rtl" aria-hidden="true" />
                  {t("chat.continueRun")}
                </Button>
              )}
              <Button size="sm" variant="ghost" onClick={() => act.mutate({ id: run.id, action: "cancel" })}>
                {t("chat.cancel")}
              </Button>
            </div>
          ) : null}
        </div>
      ) : null}

      {run.status === "failed" && run.error ? (
        <p role="alert" className="flex flex-wrap items-center gap-2 rounded-nx-md border border-nx-danger bg-nx-danger-bg px-3 py-2 text-sm text-nx-danger" data-testid="run-failed">
          <Badge tone="danger">
            <Ltr>{run.error.code}</Ltr>
          </Badge>
          {t(`chat.runError.${run.error.code}`, { defaultValue: run.error.message })}
        </p>
      ) : null}
      {run.status === "cancelled" ? <p className="text-sm text-nx-muted">{t("chat.cancelled")}</p> : null}
    </article>
  );
}
