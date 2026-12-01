import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Dialog } from "@/components/ui/Dialog";
import { Ltr } from "@/components/ui/Ltr";
import { LoadingRows } from "@/components/ui/States";
import { formatDateTime } from "@/lib/format";
import { usePullRequest } from "../backend/api/teamQueries";

function DiffLine({ line }: { line: string }) {
  const cls = line.startsWith("+") && !line.startsWith("+++") ? "bg-nx-success-bg text-nx-success" : line.startsWith("-") && !line.startsWith("---") ? "bg-nx-danger-bg text-nx-danger" : line.startsWith("@@") ? "text-nx-info" : "text-nx-muted";
  return <div className={`px-2 ${cls}`}>{line || " "}</div>;
}

/** One pull request: description, review verdicts and the diff (always left-to-right). */
export function PrDialog({ id, onClose }: { id: string; onClose(): void }) {
  const { t } = useTranslation();
  const pr = usePullRequest(id);
  const d = pr.data;
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())} title={d ? `#${d.pull_request.number} ${d.pull_request.title}` : t("common.loading")} size="xl">
      <div className="flex flex-col gap-4 p-5" data-testid="pr-detail">
        {!d ? (
          <LoadingRows />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <Badge tone={d.pull_request.status === "merged" ? "accent" : "info"}>{t(`prs.status.${d.pull_request.status}`)}</Badge>
              <Ltr>{d.pull_request.branch} → {d.pull_request.base}</Ltr>
              {d.pull_request.merge_commit ? <Ltr>{d.pull_request.merge_commit.slice(0, 8)}</Ltr> : null}
              <span className="text-nx-muted">{formatDateTime(d.pull_request.created_at)}</span>
            </div>
            {d.pull_request.body ? <p className="text-sm" dir="auto">{d.pull_request.body}</p> : null}
            <section aria-labelledby="reviews">
              <h3 id="reviews" className="mb-2 text-sm font-semibold">{t("prs.reviews")}</h3>
              {d.reviews.length === 0 ? <p className="text-sm text-nx-muted">{t("prs.noReviews")}</p> : (
                <ul className="flex flex-col gap-2">
                  {d.reviews.map((r) => (
                    <li key={r.id} className="rounded-nx-md border border-nx-border p-3 text-sm">
                      <Badge tone={r.verdict === "approve" ? "success" : "warning"}>{t(`prs.verdict.${r.verdict}`, { defaultValue: r.verdict })}</Badge>
                      <span className="ms-2 text-nx-muted">{t("prs.round", { round: r.round })}</span>
                      {r.summary ? <p className="mt-1" dir="auto">{r.summary}</p> : null}
                      {r.comments.length ? <ul className="mt-1 list-disc ps-5" dir="auto">{r.comments.map((c, i) => <li key={i}>{c}</li>)}</ul> : null}
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <section aria-labelledby="diff">
              <h3 id="diff" className="mb-2 text-sm font-semibold">{t("prs.diff")}</h3>
              <pre dir="ltr" className="max-h-[50vh] overflow-auto rounded-nx-md border border-nx-border bg-nx-surface-2 py-2 font-mono text-xs" data-testid="pr-diff">
                {d.diff ? d.diff.split("\n").map((l, i) => <DiffLine key={i} line={l} />) : t("prs.noDiff")}
              </pre>
            </section>
          </>
        )}
      </div>
    </Dialog>
  );
}
