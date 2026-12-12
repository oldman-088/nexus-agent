import { useTranslation } from "react-i18next";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Ltr } from "@/components/ui/Ltr";
import { useRunEvents } from "../backend/api/queries";
import { type Outcome, stepsOf } from "./workActivity";

const DENIED = new Set(["permission_denied", "not_allowed", "rejected", "disabled_by_policy"]);
const TONE: Record<Outcome, Tone> = { pass: "success", fail: "danger", incomplete: "warning", not_run: "warning" };

/** Every tool call a worker made on this task: what it asked for, whether it was allowed, and what came back. */
export function TaskActivity({ runId, taskId }: { runId: string | null; taskId: string }) {
  const { t } = useTranslation();
  const events = useRunEvents(runId ?? undefined).data;
  const steps = events ? stepsOf(events, taskId) : [];
  if (steps.length === 0) return null;
  return (
    <section data-testid="task-activity" aria-label={t("work.title")} className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold">{t("work.title", { count: steps.length })}</h3>
      <ol className="flex max-h-72 flex-col gap-2 overflow-auto">
        {steps.map((s, i) => (
          <li key={s.callId} className="rounded-nx-md border border-nx-border p-2 text-xs" data-testid="work-step" data-state={s.state} data-outcome={s.outcome ?? ""}>
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-nx-muted">{i + 1}</span>
              <Ltr>{t(`work.tool.${s.tool}`, { defaultValue: s.tool })}</Ltr>
              {s.input.path ? <Ltr>{String(s.input.path)}</Ltr> : null}
              {s.state === "failed" ? <Badge tone="danger">{DENIED.has(s.code ?? "") ? t("work.denied") : t("work.failed")}</Badge> : null}
              {s.outcome ? <Badge tone={TONE[s.outcome]}>{t(`work.outcome.${s.outcome}`)}</Badge> : null}
            </div>
            {s.text ? <pre className="mt-1 max-h-28 overflow-auto whitespace-pre-wrap text-nx-muted" dir="ltr">{s.text}</pre> : null}
          </li>
        ))}
      </ol>
    </section>
  );
}
