import { FileCode2, ShieldCheck } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Ltr } from "@/components/ui/Ltr";
import { ErrorState, LoadingRows } from "@/components/ui/States";
import { useAdapters } from "@/features/bridge/api/queries";
import type { AdapterInfo } from "@/features/bridge/api/schemas";
import { formatDateTime } from "@/lib/format";
import { TermsNotice } from "./TermsNotice";

const AdapterEditor = lazy(() => import("../adapters/AdapterEditor"));

export function AdaptersCard() {
  const { t } = useTranslation();
  const adapters = useAdapters();
  const [editing, setEditing] = useState<AdapterInfo | null>(null);
  return (
    <Card aria-labelledby="adapters-title">
      <CardHeader id="adapters-title" title={t("adapters.title")} description={t("adapters.description")} />
      <CardBody>
        {adapters.isPending ? (
          <LoadingRows rows={2} />
        ) : adapters.isError ? (
          <ErrorState message={t("errors.bridgeUnreachable")} offline onRetry={() => void adapters.refetch()} />
        ) : (
          <ul className="flex flex-col divide-y divide-nx-border">
            {(adapters.data ?? []).map((a) => (
              <li key={a.id} className="flex flex-col gap-2 py-3">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{a.name}</span>
                  <Ltr className="text-nx-muted">{a.id}</Ltr>
                  {a.usable ? <Badge tone="success">{t("adapters.usable")}</Badge> : <Badge tone="neutral">{t("adapters.disabled")}</Badge>}
                  {a.real_provider ? <Badge tone="warning">{t("adapters.realProvider")}</Badge> : <Badge tone="info">{t("adapters.testSite")}</Badge>}
                  {a.overridden ? <Badge tone="accent">{t("adapters.edited")}</Badge> : null}
                  <Button size="sm" className="ms-auto" onClick={() => setEditing(a)} data-testid={`edit-adapter-${a.id}`}>
                    <FileCode2 className="size-3.5" aria-hidden="true" />
                    {t("adapters.edit")}
                  </Button>
                </div>
                {a.terms_required ? (
                  a.terms_confirmed_at ? (
                    <p className="flex items-center gap-1 text-xs text-nx-muted">
                      <ShieldCheck className="size-3.5" aria-hidden="true" />
                      {t("terms.confirmedAt", { date: formatDateTime(a.terms_confirmed_at) })}
                    </p>
                  ) : (
                    <TermsNotice adapter={a} />
                  )
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </CardBody>
      <Dialog open={editing !== null} onOpenChange={(o) => (o ? undefined : setEditing(null))} title={t("adapters.editorTitle", { name: editing?.name ?? "" })} size="xl">
        {editing ? (
          <Suspense fallback={<div className="p-4"><LoadingRows /></div>}>
            <AdapterEditor adapter={editing} onClose={() => setEditing(null)} />
          </Suspense>
        ) : null}
      </Dialog>
    </Card>
  );
}
