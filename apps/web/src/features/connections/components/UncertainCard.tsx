import { AlertTriangle } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { useRunCommand, useUncertainRequests } from "@/features/bridge/api/queries";
import { formatRelative } from "@/lib/format";

/**
 * Requests whose outcome is unknown (page reloaded or tab disconnected while running). NEXUS never resends
 * them on its own: the owner reads the last reply, sends again deliberately, or dismisses.
 */
export function UncertainCard() {
  const { t } = useTranslation();
  const uncertain = useUncertainRequests();
  const run = useRunCommand();
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  const [lastReply, setLastReply] = useState<Record<string, string>>({});
  const items = (uncertain.data ?? []).filter((r) => !dismissed.has(r.request_id));
  if (items.length === 0) return null;
  return (
    <Card aria-labelledby="uncertain-title" className="border-nx-warning">
      <CardHeader
        id="uncertain-title"
        title={
          <span className="flex items-center gap-2">
            <AlertTriangle className="size-4 text-nx-warning" aria-hidden="true" />
            {t("uncertain.title")}
          </span>
        }
        description={t("uncertain.description")}
      />
      <CardBody>
        <ul className="flex flex-col gap-3">
          {items.map((r) => (
            <li key={r.request_id} className="flex flex-col gap-2 rounded-nx-md border border-nx-border p-3" data-testid="uncertain-request">
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <Ltr>{r.request_id}</Ltr>
                <span className="text-nx-muted">
                  {t("uncertain.chars", { count: r.prompt_chars })} · {formatRelative(r.created_at)}
                </span>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  onClick={() =>
                    run.mutate(
                      { tabId: r.tab_id, name: "read_last_reply", wait: true },
                      {
                        onSuccess: (res) => setLastReply((m) => ({ ...m, [r.request_id]: res.response?.content ?? "" })),
                        onError: (e) => toast("danger", e.message),
                      },
                    )
                  }
                >
                  {t("uncertain.readLast")}
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setDismissed((s) => new Set(s).add(r.request_id))}>
                  {t("uncertain.dismiss")}
                </Button>
              </div>
              {lastReply[r.request_id] !== undefined ? (
                <p className="whitespace-pre-wrap rounded-nx-sm bg-nx-surface-2 p-2 text-sm" dir="auto">
                  {lastReply[r.request_id] || t("uncertain.noReply")}
                </p>
              ) : null}
              <p className="text-xs text-nx-muted">{t("uncertain.resendHint")}</p>
            </li>
          ))}
        </ul>
      </CardBody>
    </Card>
  );
}
