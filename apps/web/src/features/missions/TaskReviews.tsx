import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Ltr } from "@/components/ui/Ltr";
import { useRunEvents } from "../backend/api/queries";
import { usePullRequest } from "../backend/api/teamQueries";
import type { PullRequest } from "../backend/api/teamSchemas";
import { sentBackOf } from "./workActivity";

function PullRequestReviews({ pr }: { pr: PullRequest }) {
  const { t } = useTranslation();
  const detail = usePullRequest(pr.id);
  return (
    <li className="rounded-nx-md border border-nx-border p-2 text-xs" data-testid="cycle-pr">
      <div className="flex flex-wrap items-center gap-2">
        <Ltr>#{pr.number}</Ltr>
        <Badge tone={pr.status === "merged" ? "accent" : "info"}>{t(`prs.status.${pr.status}`)}</Badge>
      </div>
      <ul className="mt-1 flex flex-col gap-1">
        {(detail.data?.reviews ?? []).map((r) => (
          <li key={r.id} data-testid="cycle-review" data-verdict={r.verdict}>
            <Badge tone={r.verdict === "approve" ? "success" : "warning"}>{t(`prs.verdict.${r.verdict}`, { defaultValue: r.verdict })}</Badge>
            <span className="ms-2 text-nx-muted">{t("prs.round", { round: r.round })}</span>
            {r.summary ? <p className="mt-1" dir="auto">{r.summary}</p> : null}
            {r.comments.length ? <ul className="mt-1 list-disc ps-5" dir="auto">{r.comments.map((c, i) => <li key={i}>{c}</li>)}</ul> : null}
          </li>
        ))}
      </ul>
    </li>
  );
}

/** How a task got to its result: attempts that were sent back, then each pull request with its review verdicts. */
export function TaskReviews({ runId, taskId, pullRequests }: { runId: string | null; taskId: string; pullRequests: PullRequest[] }) {
  const { t } = useTranslation();
  const events = useRunEvents(runId ?? undefined).data;
  const sentBack = events ? sentBackOf(events, taskId) : [];
  if (sentBack.length === 0 && pullRequests.length === 0) return null;
  return (
    <section data-testid="task-cycles" aria-label={t("work.cycles.title")} className="flex flex-col gap-2">
      <h3 className="text-sm font-semibold">{t("work.cycles.title")}</h3>
      <ol className="flex max-h-72 flex-col gap-2 overflow-auto">
        {sentBack.map((s, i) => (
          <li key={`${s.attempt}-${i}`} className="rounded-nx-md border border-nx-warning p-2 text-xs" data-testid="cycle-sent-back">
            <p>{t(s.willRetry ? "work.cycles.sentBack" : "work.cycles.stopped", { attempt: s.attempt })} — <Ltr>{s.code}</Ltr></p>
            <p className="mt-1 whitespace-pre-wrap text-nx-muted" dir="auto">{s.message}</p>
          </li>
        ))}
        {pullRequests.map((pr) => <PullRequestReviews key={pr.id} pr={pr} />)}
      </ol>
    </section>
  );
}
