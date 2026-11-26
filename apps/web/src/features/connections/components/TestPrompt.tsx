import { Send, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Field, Textarea } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { useCancelRequest, useSendPrompt } from "@/features/bridge/api/queries";
import { useStreams } from "@/features/bridge/store/streams";
import { StreamingResult } from "./StreamingResult";

export function TestPrompt({ tabId, onDone }: { tabId: string; onDone?(ok: boolean): void }) {
  const { t } = useTranslation();
  const [text, setText] = useState(() => t("prompt.default"));
  const [requestId, setRequestId] = useState<string | null>(null);
  const send = useSendPrompt();
  const cancel = useCancelRequest();
  const status = useStreams((s) => (requestId ? s.entries[requestId]?.status : undefined));
  const running = status === "queued" || status === "running";
  // Report each request's outcome once. The callback is kept in a ref so a new function identity from the
  // parent does not re-run the effect.
  const onDoneRef = useRef(onDone);
  useEffect(() => {
    onDoneRef.current = onDone;
  });
  const reported = useRef<string | null>(null);
  useEffect(() => {
    if (!requestId || reported.current === requestId) return;
    if (status === "completed" || status === "failed" || status === "uncertain" || status === "cancelled") {
      reported.current = requestId;
      onDoneRef.current?.(status === "completed");
    }
  }, [requestId, status]);

  return (
    <div className="flex flex-col gap-3">
      <Field label={t("prompt.label")}>
        {(id) => <Textarea id={id} rows={3} value={text} onChange={(e) => setText(e.target.value)} dir="auto" />}
      </Field>
      <div className="flex gap-2">
        <Button
          variant="primary"
          disabled={!text.trim() || send.isPending || running}
          onClick={() =>
            send.mutate(
              { tab_id: tabId, text, idempotency_key: crypto.randomUUID() },
              {
                onSuccess: (r) => {
                  useStreams.getState().setStatus(r.request.request_id, tabId, r.request.status, null);
                  setRequestId(r.request.request_id);
                },
                onError: (e) => toast("danger", e.message),
              },
            )
          }
        >
          <Send className="size-4 nx-flip-rtl" aria-hidden="true" />
          {t("prompt.send")}
        </Button>
        {running && requestId ? (
          <Button variant="danger" onClick={() => cancel.mutate(requestId)}>
            <Square className="size-4" aria-hidden="true" />
            {t("prompt.cancel")}
          </Button>
        ) : null}
      </div>
      {requestId ? <StreamingResult requestId={requestId} /> : null}
    </div>
  );
}
