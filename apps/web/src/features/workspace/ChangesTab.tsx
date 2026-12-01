import { useTranslation } from "react-i18next";
import { DiffView } from "@/components/ui/DiffView";
import { Ltr } from "@/components/ui/Ltr";
import { formatRelative } from "@/lib/format";
import type { Workspace } from "./api";

export function ChangesTab({ workspace }: { workspace: Workspace }) {
  const { t } = useTranslation();
  const { git } = workspace;
  return (
    <div className="flex flex-col gap-4">
      <section aria-labelledby="uncommitted">
        <h2 id="uncommitted" className="mb-2 text-sm font-semibold">{t("workspace.uncommitted")}</h2>
        {git.status.length === 0 ? (
          <p className="text-sm text-nx-muted">{t("workspace.clean")}</p>
        ) : (
          <>
            <ul className="mb-2">{git.status.map((line) => <li key={line}><Ltr>{line}</Ltr></li>)}</ul>
            {git.diff ? <DiffView diff={git.diff} label={t("workspace.uncommittedDiff")} testId="uncommitted-diff" /> : null}
          </>
        )}
      </section>
      <section aria-labelledby="commits">
        <h2 id="commits" className="mb-2 text-sm font-semibold">{t("workspace.commits")}</h2>
        {git.commits.length === 0 ? <p className="text-sm text-nx-muted">{t("workspace.noCommits")}</p> : (
          <ul className="flex flex-col gap-1" data-testid="commit-list">
            {git.commits.map((c) => (
              <li key={c.sha} className="flex flex-wrap items-center gap-2 text-sm"><Ltr>{c.sha}</Ltr><span dir="auto">{c.subject}</span><span className="ms-auto text-xs text-nx-muted">{formatRelative(c.at)}</span></li>
            ))}
          </ul>
        )}
      </section>
      {git.history ? <DiffView diff={git.history} label={t("workspace.history")} testId="history-diff" /> : null}
    </div>
  );
}
