import { FlaskConical } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { useRunCommand } from "@/features/bridge/api/queries";
import { type SelectorReport, SelectorReportSchema } from "@/features/bridge/api/schemas";

/** Runs the read-only selector_test command in the tab and shows each selector's match count. */
export function SelectorTest({ tabId, onResult }: { tabId: string; onResult?(passed: boolean): void }) {
  const { t } = useTranslation();
  const run = useRunCommand();
  const [report, setReport] = useState<SelectorReport | null>(null);
  return (
    <div className="flex flex-col gap-3">
      <div>
        <Button
          onClick={() =>
            run.mutate(
              { tabId, name: "selector_test", wait: true },
              {
                onSuccess: (r) => {
                  const parsed = SelectorReportSchema.safeParse(r.response?.data);
                  if (!parsed.success) {
                    toast("danger", r.response?.error?.message ?? t("errors.generic"));
                    onResult?.(false);
                    return;
                  }
                  setReport(parsed.data);
                  onResult?.(parsed.data.passed);
                },
                onError: (e) => toast("danger", e.message),
              },
            )
          }
          disabled={run.isPending}
          data-testid="selector-test"
        >
          <FlaskConical className="size-4" aria-hidden="true" />
          {t("selectors.run")}
        </Button>
      </div>
      {report ? (
        <div data-testid="selector-report" data-passed={report.passed}>
          <p className="mb-2 text-sm">
            <Badge tone={report.passed ? "success" : "danger"}>{report.passed ? t("selectors.passed") : t("selectors.failed")}</Badge>
          </p>
          <table className="w-full text-xs">
            <thead className="text-nx-muted">
              <tr>
                <th scope="col" className="py-1 pe-2 text-start font-medium">{t("selectors.name")}</th>
                <th scope="col" className="py-1 pe-2 text-start font-medium">{t("selectors.selector")}</th>
                <th scope="col" className="py-1 text-start font-medium">{t("selectors.matches")}</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(report.selectors).map(([name, s]) => (
                <tr key={name} className="border-t border-nx-border">
                  <td className="py-1 pe-2"><Ltr>{name}</Ltr></td>
                  <td className="py-1 pe-2"><Ltr>{s.selector}</Ltr></td>
                  <td className="py-1">
                    <Badge tone={!s.valid ? "danger" : s.visible > 0 ? "success" : "neutral"}>
                      {s.valid ? `${s.visible}/${s.count}` : t("selectors.invalid")}
                    </Badge>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </div>
  );
}
