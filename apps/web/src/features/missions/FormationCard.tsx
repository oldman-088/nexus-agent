import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { formationView } from "./formation";

/** Who the General Manager chose and on which model, and who it passed over and why. Only recorded facts are shown. */
export function FormationCard({ formed }: { formed: Record<string, unknown> | null | undefined }) {
  const { t } = useTranslation();
  const view = formationView(formed);
  if (view.workers.length === 0 && view.skipped.length === 0) return null;
  return (
    <Card data-testid="formation-card">
      <CardHeader title={t("formation.title")} />
      <CardBody className="flex flex-col gap-3">
        <ul className="flex flex-col gap-1">
          {view.workers.map((w) => (
            <li key={w.agentId} className="flex flex-wrap items-center gap-2 text-sm" data-testid="formation-worker" data-mock={w.mock ? "1" : "0"}>
              <span dir="auto">{w.name}</span>
              <Ltr>{w.role}</Ltr>
              {w.provider ? <Ltr>{w.provider}{w.model ? ` / ${w.model}` : ""}</Ltr> : null}
              <Badge tone={w.mock ? "warning" : "success"}>{w.mock ? t("formation.demo") : t("formation.real")}</Badge>
            </li>
          ))}
        </ul>
        {view.mockWorkers.length > 0 ? <p role="status" className="text-xs text-nx-warning" data-testid="formation-demo-warning">{t("formation.demoWarning")}</p> : null}
        {view.skipped.length > 0 ? (
          <div>
            <p className="text-xs font-medium text-nx-muted">{t("formation.skipped")}</p>
            <ul className="mt-1 flex flex-col gap-1">
              {view.skipped.map((s) => (
                <li key={`${s.agentId}-${s.reason}`} className="flex flex-wrap items-center gap-2 text-sm" data-testid="formation-skipped">
                  <span dir="auto">{s.name}</span>
                  <Badge tone="neutral">{t(`formation.reason.${s.reason}`, { defaultValue: s.reason })}</Badge>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </CardBody>
    </Card>
  );
}
