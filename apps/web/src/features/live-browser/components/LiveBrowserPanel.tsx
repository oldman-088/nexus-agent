import { ArrowLeft, ArrowRight, Crosshair, ExternalLink, Play } from "lucide-react";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Input, Select } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { EmptyState } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { useFocusTab, useLaunchBrowser, useResumeTab, useTabs } from "@/features/bridge/api/queries";
import { TabStateBadge } from "@/features/connections/components/TabStateBadge";
import { useLiveView } from "../hooks/useLiveView";
import { useLiveBrowser } from "../store/liveStore";
import { LiveScreen } from "./LiveScreen";

export function LiveBrowserPanel() {
  const { t } = useTranslation();
  const { open, tabId, needsYou, reason, close, clearNeedsYou } = useLiveBrowser();
  const tab = (useTabs().data ?? []).find((x) => x.tab_id === tabId) ?? null;
  const imgRef = useRef<HTMLImageElement | null>(null);
  const live = useLiveView(tabId, open, imgRef);
  const resume = useResumeTab();
  const focus = useFocusTab();
  const launch = useLaunchBrowser();
  const [url, setUrl] = useState("");
  const waiting = needsYou || tab?.state === "WAITING_FOR_USER";

  const onResume = (): void => {
    if (!tabId) return;
    resume.mutate(tabId, {
      onSuccess: () => {
        clearNeedsYou(tabId);
        toast("success", t("live.resumed"));
      },
      onError: () => toast("danger", t("errors.generic")),
    });
  };

  const onFocus = (): void => {
    if (!tabId) return;
    focus.mutate(tabId, {
      onSuccess: (r) => toast("info", r.method === "cdp" ? t("live.focusedCdp") : t("live.focusedAttention")),
      onError: () => toast("danger", t("live.focusFailed")),
    });
  };

  return (
    <Dialog open={open} onOpenChange={(o) => (o ? undefined : close())} title={t("live.title")} description={tab?.page_title || undefined} size="xl">
      <div className="flex flex-col gap-3 p-4">
        {waiting ? (
          <div role="alert" className="flex flex-wrap items-center gap-3 rounded-nx-md border border-nx-warning bg-nx-warning-bg px-4 py-3 text-nx-warning">
            <div className="min-w-0 flex-1">
              <p className="font-semibold">{t("live.needsYou")}</p>
              <p className="text-sm">{t("live.needsYouHelp")}</p>
              {reason || tab?.waiting_reason ? <p className="mt-1 text-xs">{reason ?? tab?.waiting_reason}</p> : null}
            </div>
            <Button variant="primary" onClick={onResume} disabled={resume.isPending}>
              <Play className="size-4 nx-flip-rtl" aria-hidden="true" />
              {t("live.resume")}
            </Button>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center gap-2">
          {tab ? <TabStateBadge state={tab.state} /> : null}
          <Badge tone={live.status === "streaming" ? "success" : live.status === "unavailable" ? "neutral" : "warning"}>
            {t(`live.status.${live.status}`)}
          </Badge>
          <div className="ms-auto flex items-center gap-2">
            <Button size="sm" onClick={onFocus}>
              <Crosshair className="size-4" aria-hidden="true" />
              {t("live.focusTab")}
            </Button>
          </div>
        </div>

        {live.status === "unavailable" ? (
          <EmptyState
            title={t("live.unavailableTitle")}
            description={t(`live.unavailable.${live.reason ?? "no_managed_browser"}`, { defaultValue: t("live.unavailable.no_managed_browser") })}
            action={
              <Button
                variant="primary"
                onClick={() =>
                  launch.mutate(tab?.page_url ?? null, {
                    onSuccess: (r) => toast(r.error ? "danger" : "info", r.error ? t("live.chromeNotFound") : t("live.launched")),
                  })
                }
              >
                <ExternalLink className="size-4" aria-hidden="true" />
                {t("live.openManaged")}
              </Button>
            }
          />
        ) : (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="ghost" aria-label={t("live.back")} onClick={() => live.send({ type: "history", direction: "back" })}>
                <ArrowLeft className="size-4 nx-flip-rtl" aria-hidden="true" />
              </Button>
              <Button size="sm" variant="ghost" aria-label={t("live.forward")} onClick={() => live.send({ type: "history", direction: "forward" })}>
                <ArrowRight className="size-4 nx-flip-rtl" aria-hidden="true" />
              </Button>
              <form
                className="flex min-w-48 flex-1 items-center gap-2"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (url.trim()) live.send({ type: "navigate", url: url.trim() });
                }}
              >
                <Input dir="ltr" aria-label={t("live.url")} value={url || live.info.url} onChange={(e) => setUrl(e.target.value)} className="h-8 font-mono text-xs" />
              </form>
              {live.tabs.length > 1 ? (
                <Select
                  aria-label={t("live.switchTab")}
                  className="h-8 max-w-56"
                  value={live.info.targetId ?? ""}
                  onChange={(e) => live.send({ type: "switch", target_id: e.target.value })}
                >
                  {live.tabs.map((x) => (
                    <option key={x.target_id} value={x.target_id}>
                      {x.title || x.url || x.target_id}
                    </option>
                  ))}
                </Select>
              ) : null}
            </div>
            <LiveScreen imgRef={imgRef} send={live.send} toPage={live.toPage} />
            <p className="text-xs text-nx-muted">
              {t("live.hint")} {live.info.url ? <Ltr>{live.info.url}</Ltr> : null}
            </p>
          </>
        )}
      </div>
    </Dialog>
  );
}
