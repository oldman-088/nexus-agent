import { useTranslation } from "react-i18next";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Ltr } from "@/components/ui/Ltr";
import { formatRelative } from "@/lib/format";
import type { PullRequest } from "../backend/api/teamSchemas";

const TONE: Record<PullRequest["status"], Tone> = { open: "info", approved: "success", changes_requested: "warning", merged: "accent", closed: "neutral", conflict: "danger" };

export function PrTable({ prs, onOpen, showMission = false }: { prs: PullRequest[]; onOpen(id: string): void; showMission?: boolean }) {
  const { t } = useTranslation();
  return (
    <div className="overflow-x-auto rounded-nx-lg border border-nx-border bg-nx-surface">
      <table className="w-full text-sm" data-testid="pr-table">
        <thead className="text-xs text-nx-muted">
          <tr>
            <th scope="col" className="p-3 text-start font-medium">#</th>
            <th scope="col" className="p-3 text-start font-medium">{t("prs.colTitle")}</th>
            <th scope="col" className="p-3 text-start font-medium">{t("prs.colStatus")}</th>
            <th scope="col" className="p-3 text-start font-medium">{t("prs.colVerdict")}</th>
            <th scope="col" className="p-3 text-start font-medium">{t("prs.colChange")}</th>
            <th scope="col" className="p-3 text-start font-medium">{t("prs.colCreated")}</th>
          </tr>
        </thead>
        <tbody>
          {prs.map((p) => (
            <tr key={p.id} className="border-t border-nx-border" data-testid="pr-row" data-status={p.status}>
              <td className="p-3"><Ltr>#{p.number}</Ltr></td>
              <td className="max-w-80 p-3">
                <button type="button" className="block max-w-full truncate text-start text-nx-accent hover:underline" onClick={() => onOpen(p.id)} dir="auto">{p.title}</button>
                <Ltr className="text-nx-muted">{p.branch}</Ltr>
                {showMission ? <span className="block text-xs text-nx-muted"><Ltr>{p.mission_id}</Ltr></span> : null}
              </td>
              <td className="p-3"><Badge tone={TONE[p.status]}>{t(`prs.status.${p.status}`)}</Badge></td>
              <td className="p-3">{p.verdict ? <Badge tone={p.verdict === "approve" ? "success" : "warning"}>{t(`prs.verdict.${p.verdict}`, { defaultValue: p.verdict })}</Badge> : "—"}</td>
              <td className="p-3"><Ltr><span className="text-nx-success">+{p.additions}</span> <span className="text-nx-danger">−{p.deletions}</span></Ltr></td>
              <td className="p-3 text-nx-muted">{formatRelative(p.created_at)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
