import { ArrowDown, ArrowUp, X } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { useCancelRequest, useReorderQueue, useTabDetail } from "@/features/bridge/api/queries";
import { formatRelative } from "@/lib/format";

/** The tab's queue (one request runs at a time), with reorder and cancel, plus its recent events. */
export function TabQueue({ tabId }: { tabId: string }) {
  const { t } = useTranslation();
  const detail = useTabDetail(tabId);
  const reorder = useReorderQueue();
  const cancel = useCancelRequest();
  const data = detail.data;
  if (!data) return null;
  const ids = data.queued_requests.map((r) => r.request_id);
  const move = (index: number, delta: number): void => {
    const next = ids.slice();
    const [item] = next.splice(index, 1);
    if (!item) return;
    next.splice(index + delta, 0, item);
    reorder.mutate({ tabId, ids: next }, { onError: (e) => toast("danger", e.message) });
  };
  return (
    <div className="grid gap-4 md:grid-cols-2">
      <section aria-label={t("tabs.queue")}>
        <h3 className="mb-2 text-sm font-semibold">{t("tabs.queue")}</h3>
        {data.queued_requests.length === 0 && !data.current_request_id ? (
          <p className="text-sm text-nx-muted">{t("tabs.queueEmpty")}</p>
        ) : (
          <ol className="flex flex-col gap-1 text-sm">
            {data.current_request_id ? (
              <li className="flex items-center gap-2 rounded-nx-sm bg-nx-surface-2 px-2 py-1">
                <span className="text-nx-muted">{t("tabs.running")}</span>
                <Ltr>{data.current_request_id}</Ltr>
              </li>
            ) : null}
            {data.queued_requests.map((r, i) => (
              <li key={r.request_id} className="flex items-center gap-1 rounded-nx-sm px-2 py-1">
                <span className="text-nx-muted">{i + 1}.</span>
                <Ltr className="flex-1">{r.request_id}</Ltr>
                <Button size="sm" variant="ghost" aria-label={t("tabs.moveUp")} disabled={i === 0} onClick={() => move(i, -1)}>
                  <ArrowUp className="size-3.5" aria-hidden="true" />
                </Button>
                <Button size="sm" variant="ghost" aria-label={t("tabs.moveDown")} disabled={i === ids.length - 1} onClick={() => move(i, 1)}>
                  <ArrowDown className="size-3.5" aria-hidden="true" />
                </Button>
                <Button size="sm" variant="ghost" aria-label={t("tabs.cancelRequest")} onClick={() => cancel.mutate(r.request_id)}>
                  <X className="size-3.5" aria-hidden="true" />
                </Button>
              </li>
            ))}
          </ol>
        )}
      </section>
      <section aria-label={t("tabs.events")}>
        <h3 className="mb-2 text-sm font-semibold">{t("tabs.events")}</h3>
        <ul className="flex max-h-48 flex-col gap-1 overflow-auto text-xs">
          {(data.events ?? [])
            .slice()
            .reverse()
            .map((e, i) => (
              <li key={`${e.ts}-${i}`} className="flex gap-2">
                <span className="shrink-0 text-nx-muted">{formatRelative(e.ts)}</span>
                <Ltr>{e.kind}</Ltr>
                {e.detail ? <span className="truncate text-nx-muted">{e.detail}</span> : null}
              </li>
            ))}
        </ul>
      </section>
    </div>
  );
}
