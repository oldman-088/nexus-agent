import { ChevronDown, Crosshair, MonitorPlay, Play } from "lucide-react";
import { Fragment, useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { useFocusTab, useResumeTab, useTabs } from "@/features/bridge/api/queries";
import { BLOCKED } from "@/features/connections/states";
import { useLiveBrowser } from "@/features/live-browser/store/liveStore";
import { useWizard } from "../store/wizard";
import { TabQueue } from "./TabQueue";
import { TabStateBadge } from "./TabStateBadge";

export function TabsCard() {
  const { t } = useTranslation();
  const tabs = useTabs();
  const [expanded, setExpanded] = useState<string | null>(null);
  const showLive = useLiveBrowser((s) => s.show);
  const resume = useResumeTab();
  const focus = useFocusTab();
  const startWizard = useWizard((s) => s.start);

  return (
    <Card aria-labelledby="tabs-title">
      <CardHeader id="tabs-title" title={t("tabs.title")} description={t("tabs.description")} />
      <CardBody>
        {tabs.isPending ? (
          <LoadingRows />
        ) : tabs.isError ? (
          <ErrorState message={t("errors.bridgeUnreachable")} offline onRetry={() => void tabs.refetch()} />
        ) : tabs.data.length === 0 ? (
          <EmptyState title={t("tabs.emptyTitle")} description={t("tabs.emptyDescription")} action={<Button variant="primary" onClick={startWizard}>{t("connections.connectBrowser")}</Button>} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="text-start text-xs text-nx-muted">
                <tr>
                  <th scope="col" className="py-2 pe-3 text-start font-medium">{t("tabs.colTab")}</th>
                  <th scope="col" className="py-2 pe-3 text-start font-medium">{t("tabs.colProvider")}</th>
                  <th scope="col" className="py-2 pe-3 text-start font-medium">{t("tabs.colState")}</th>
                  <th scope="col" className="py-2 pe-3 text-start font-medium">{t("tabs.colQueue")}</th>
                  <th scope="col" className="py-2 pe-3 text-start font-medium">{t("tabs.colScript")}</th>
                  <th scope="col" className="py-2 text-start font-medium">{t("tabs.colActions")}</th>
                </tr>
              </thead>
              <tbody>
                {tabs.data.map((tab) => (
                  <Fragment key={tab.tab_id}>
                    <tr className="border-t border-nx-border align-top" data-testid="tab-row" data-state={tab.state}>
                      <td className="py-2 pe-3">
                        <div className="font-medium">{tab.page_title || t("tabs.untitled")}</div>
                        <Ltr className="text-nx-muted">{tab.page_url}</Ltr>
                        {tab.last_error ? <p className="mt-1 text-xs text-nx-danger">{tab.last_error}</p> : null}
                      </td>
                      <td className="py-2 pe-3"><Ltr>{tab.adapter_id}</Ltr></td>
                      <td className="py-2 pe-3">
                        <div className="flex flex-col items-start gap-1">
                          <TabStateBadge state={tab.state} />
                          {tab.agent_state ? <span className="text-xs text-nx-muted">{t(`agentState.${tab.agent_state}`)}</span> : null}
                        </div>
                      </td>
                      <td className="py-2 pe-3">{(tab.current_request_id ? 1 : 0) + tab.queue.length}</td>
                      <td className="py-2 pe-3"><Ltr>{tab.script_version}</Ltr></td>
                      <td className="py-2">
                        <div className="flex flex-wrap gap-1">
                          {BLOCKED.has(tab.state) ? (
                            <Button size="sm" variant="primary" onClick={() => resume.mutate(tab.tab_id, { onError: (e) => toast("danger", e.message) })}>
                              <Play className="size-3.5 nx-flip-rtl" aria-hidden="true" />
                              {t("live.resume")}
                            </Button>
                          ) : null}
                          <Button size="sm" onClick={() => showLive(tab.tab_id, { needsYou: tab.state === "WAITING_FOR_USER", reason: tab.waiting_reason })}>
                            <MonitorPlay className="size-3.5" aria-hidden="true" />
                            {t("tabs.liveView")}
                          </Button>
                          <Button size="sm" variant="ghost" onClick={() => focus.mutate(tab.tab_id)} aria-label={t("live.focusTab")}>
                            <Crosshair className="size-3.5" aria-hidden="true" />
                          </Button>
                          <Button size="sm" variant="ghost" aria-expanded={expanded === tab.tab_id} aria-label={t("tabs.details")} onClick={() => setExpanded(expanded === tab.tab_id ? null : tab.tab_id)}>
                            <ChevronDown className="size-3.5" aria-hidden="true" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                    {expanded === tab.tab_id ? (
                      <tr>
                        <td colSpan={6} className="pb-4">
                          <TabQueue tabId={tab.tab_id} />
                        </td>
                      </tr>
                    ) : null}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardBody>
    </Card>
  );
}
