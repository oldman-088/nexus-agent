import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { formatDateTime } from "@/lib/format";
import type { Recovery, Task } from "../backend/api/teamSchemas";

const TONE: Record<Recovery["state"], Tone> = { waiting: "info", checking: "accent", released: "success", needs_intervention: "warning", closed: "neutral" };

/** What NEXUS is doing about requests whose outcome is unknown: how often it checked, what it found, when it looks next. */
export function RecoveryPanel({ records, tasks }: { records: Recovery[]; tasks: Task[] }) {
  const { t } = useTranslation();
  if (records.length === 0) return null;
  const needsYou = records.some((r) => r.state === "needs_intervention");
  return (
    <Card data-testid="recovery-panel">
      <CardHeader title={t("recovery.title")} />
      <CardBody className="flex flex-col gap-3">
        <p className="text-sm text-nx-muted">{t("recovery.help")}</p>
        <ul className="flex flex-col gap-2">
          {records.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2 rounded-nx-md border border-nx-border p-3 text-sm" data-testid="recovery-item" data-state={r.state}>
              <span className="font-medium" dir="auto">{tasks.find((x) => x.id === r.task_id)?.title ?? t("recovery.planning")}</span>
              <Badge tone={TONE[r.state]}>{t(`recovery.state.${r.state}`)}</Badge>
              {r.decision ? <span>{t(`recovery.decision.${r.decision}`, { defaultValue: r.decision })}</span> : null}
              <span className="text-nx-muted">{t("recovery.checks", { done: r.checks, max: r.max_checks })}</span>
              {r.next_check_at ? <span className="text-nx-muted">{t("recovery.next", { at: formatDateTime(r.next_check_at) })}</span> : null}
            </li>
          ))}
        </ul>
        {needsYou ? (
          <p role="alert" className="text-sm text-nx-warning">
            {t("recovery.needsYou")} <Link to="/operations" className="underline">{t("recovery.openOperations")}</Link>
          </p>
        ) : null}
      </CardBody>
    </Card>
  );
}
