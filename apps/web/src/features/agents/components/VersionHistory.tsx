import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { EmptyState, LoadingRows } from "@/components/ui/States";
import { formatDateTime } from "@/lib/format";
import { useDiff, useVersions } from "../../backend/api/queries";

const show = (v: unknown): string => (typeof v === "string" ? v : JSON.stringify(v, null, 2));

/** Immutable version list with a field-by-field comparison of any two versions. */
export function VersionHistory({ agentId }: { agentId: string }) {
  const { t } = useTranslation();
  const versions = useVersions(agentId);
  const [pick, setPick] = useState<{ a: number | null; b: number | null }>({ a: null, b: null });
  const list = versions.data ?? [];
  const to = pick.b ?? list[0]?.version ?? null;
  const from = pick.a ?? list[1]?.version ?? null;
  const diff = useDiff(agentId, from, to);

  return (
    <Card aria-labelledby="versions-title">
      <CardHeader id="versions-title" title={t("agents.versionsTitle")} description={t("agents.versionsHelp")} />
      <CardBody className="flex flex-col gap-4">
        {versions.isPending ? (
          <LoadingRows rows={2} />
        ) : (
          <>
            <ol className="flex flex-col gap-1 text-sm" data-testid="version-list">
              {list.map((v) => (
                <li key={v.id} className="flex flex-wrap items-center gap-3 rounded-nx-sm px-2 py-1 hover:bg-nx-surface-2">
                  <strong>v{v.version}</strong>
                  <span className="text-nx-muted">{formatDateTime(v.created_at)}</span>
                  {v.note ? <span className="flex-1 truncate">{v.note}</span> : <span className="flex-1" />}
                  <label className="flex items-center gap-1 text-xs">
                    <input type="radio" name="from" checked={from === v.version} onChange={() => setPick((p) => ({ ...p, a: v.version }))} />
                    {t("agents.diffFrom")}
                  </label>
                  <label className="flex items-center gap-1 text-xs">
                    <input type="radio" name="to" checked={to === v.version} onChange={() => setPick((p) => ({ ...p, b: v.version }))} />
                    {t("agents.diffTo")}
                  </label>
                </li>
              ))}
            </ol>
            {list.length < 2 ? (
              <EmptyState title={t("agents.onlyOneVersion")} />
            ) : diff.data ? (
              diff.data.changes.length === 0 ? (
                <p className="text-sm text-nx-muted">{t("agents.noDifferences")}</p>
              ) : (
                <div className="overflow-x-auto" data-testid="version-diff">
                  <table className="w-full text-xs">
                    <thead className="text-nx-muted">
                      <tr>
                        <th scope="col" className="py-1 pe-3 text-start font-medium">{t("agents.diffField")}</th>
                        <th scope="col" className="py-1 pe-3 text-start font-medium">{t("agents.diffBefore", { version: diff.data.from })}</th>
                        <th scope="col" className="py-1 text-start font-medium">{t("agents.diffAfter", { version: diff.data.to })}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {diff.data.changes.map((c) => (
                        <tr key={c.field} className="border-t border-nx-border align-top">
                          <td className="py-2 pe-3"><Ltr>{c.field}</Ltr></td>
                          <td className="py-2 pe-3"><pre dir="ltr" className="whitespace-pre-wrap rounded-nx-sm bg-nx-danger-bg p-2 font-mono text-nx-danger">{show(c.before)}</pre></td>
                          <td className="py-2"><pre dir="ltr" className="whitespace-pre-wrap rounded-nx-sm bg-nx-success-bg p-2 font-mono text-nx-success">{show(c.after)}</pre></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )
            ) : null}
          </>
        )}
      </CardBody>
    </Card>
  );
}
