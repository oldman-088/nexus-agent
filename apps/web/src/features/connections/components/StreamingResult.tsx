import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Badge } from "@/components/ui/Badge";
import { Ltr } from "@/components/ui/Ltr";
import { bridgeFetch } from "@/features/bridge/api/client";
import { NormalizedResponseSchema, RequestSummarySchema } from "@/features/bridge/api/schemas";
import { useStreams } from "@/features/bridge/store/streams";
import { formatDuration } from "@/lib/format";

const FINAL = new Set(["completed", "failed", "cancelled", "uncertain"]);

/** Shows one request's text as it streams, then its normalized response. Keyed by request id. */
export function StreamingResult({ requestId }: { requestId: string }) {
  const { t } = useTranslation();
  const entry = useStreams((s) => s.entries[requestId]);
  const status = entry?.status ?? "queued";
  const final = FINAL.has(status);
  const response = useQuery({
    queryKey: ["bridge", "request", requestId, final],
    queryFn: () => bridgeFetch(`/v1/requests/${requestId}`, z.object({ request: RequestSummarySchema, response: NormalizedResponseSchema })),
    enabled: final,
  });
  const normalized = response.data?.response;
  const text = normalized?.content || entry?.text || "";
  return (
    <div className="flex flex-col gap-2" data-testid="streaming-result" data-status={status}>
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Badge tone={status === "completed" ? "success" : final ? "danger" : "info"}>{t(`requestStatus.${status}`)}</Badge>
        {normalized ? <span className="text-nx-muted">{formatDuration(normalized.duration_ms)}</span> : null}
        {normalized?.error ? <Ltr>{normalized.error.code}</Ltr> : null}
      </div>
      <div aria-live="polite" className="min-h-16 whitespace-pre-wrap rounded-nx-md border border-nx-border bg-nx-surface-2 p-3 text-sm" dir="auto">
        {text || <span className="text-nx-muted">{t("prompt.waiting")}</span>}
      </div>
      {normalized ? (
        <details className="text-xs">
          <summary className="cursor-pointer text-nx-muted">{t("prompt.normalized")}</summary>
          <pre dir="ltr" className="mt-2 overflow-auto rounded-nx-md bg-nx-surface-2 p-3 font-mono">
            {JSON.stringify({ ...normalized, content: `<${normalized.content.length} chars>` }, null, 2)}
          </pre>
        </details>
      ) : null}
    </div>
  );
}
