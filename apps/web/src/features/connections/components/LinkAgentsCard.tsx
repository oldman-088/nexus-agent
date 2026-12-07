import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Select } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { useAgents, useConnections, useCreateConnection, useSaveAgent } from "@/features/backend/api/queries";
import { useAdapters, useBrowserProfiles, useTabs } from "@/features/bridge/api/queries";
import { profileTitle } from "../profileName";

/**
 * Links agents to the browser profiles that already exist: pick a profile for each agent, and every agent whose profile
 * holds a paired tab gets a connection to that tab. Nothing is opened, enabled or run from here.
 */
export function LinkAgentsCard() {
  const { t } = useTranslation();
  const agents = [...(useAgents().data ?? [])].sort((a, b) => a.created_at - b.created_at);
  const connections = useConnections().data?.connections ?? [];
  const profiles = useBrowserProfiles().data?.profiles ?? [];
  const tabs = useTabs().data ?? [];
  const adapters = useAdapters().data ?? [];
  const createConnection = useCreateConnection();
  const saveAgent = useSaveAgent();
  const [choice, setChoice] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);

  // Default: the n-th agent takes the n-th profile that no agent has a connection through yet.
  const usedProfile = (agentId: string): string | undefined => {
    const a = agents.find((x) => x.id === agentId);
    const conn = connections.find((c) => c.id === a?.spec.connection_id);
    const tabId = typeof conn?.config.tab_id === "string" ? conn.config.tab_id : "";
    return profiles.find((p) => tabId && p.tab_ids.includes(tabId))?.id;
  };
  const guess = (index: number): string => profiles[index]?.id ?? "";
  const profileOf = (agentId: string, index: number): string => choice[agentId] ?? usedProfile(agentId) ?? guess(index);

  const plan = agents.map((a, i) => {
    const pid = profileOf(a.id, i);
    const profile = profiles.find((p) => p.id === pid);
    const tab = tabs.find((x) => x.connected && profile?.tab_ids.includes(x.tab_id));
    const linked = Boolean(tab && connections.find((c) => c.id === a.spec.connection_id)?.config.tab_id === tab.tab_id);
    return { agent: a, profile, tab, linked };
  });
  const todo = plan.filter((r) => r.tab && !r.linked);

  const run = async (): Promise<void> => {
    setBusy(true);
    let done = 0;
    try {
      for (const { agent, tab } of todo) {
        if (!tab) continue;
        const adapter = adapters.find((x) => x.id === tab.adapter_id);
        const existing = connections.find((c) => c.config.tab_id === tab.tab_id);
        const conn =
          existing ??
          (await createConnection.mutateAsync({
            kind: "browser_session",
            name: `${agent.name}`.slice(0, 120),
            config: { tab_id: tab.tab_id },
            terms_confirmed: Boolean(adapter?.terms_confirmed_at),
          }));
        await saveAgent.mutateAsync({ spec: { ...agent.spec, connection_id: conn.id }, note: t("linkAgents.note") });
        done += 1;
      }
      toast("success", t("linkAgents.done", { count: done }));
    } catch (e) {
      toast("danger", e instanceof Error ? e.message : t("errors.generic"));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card aria-labelledby="link-agents-title">
      <CardHeader id="link-agents-title" title={t("linkAgents.title")} description={t("linkAgents.description")} />
      <CardBody className="flex flex-col gap-3">
        {agents.length === 0 ? (
          <p className="text-sm text-nx-muted">{t("readiness.empty")}</p>
        ) : (
          <ul className="flex flex-col divide-y divide-nx-border" data-testid="link-agents-list">
            {plan.map(({ agent, profile, tab, linked }, i) => (
              <li key={agent.id} className="flex flex-wrap items-center gap-3 py-2 text-sm">
                <span className="min-w-0 flex-1 truncate font-medium">{agent.name}</span>
                <Select
                  aria-label={t("linkAgents.profile")}
                  value={profile?.id ?? ""}
                  onChange={(e) => setChoice((c) => ({ ...c, [agent.id]: e.target.value }))}
                  className="h-9 w-auto"
                  disabled={busy}
                >
                  {profiles.map((p) => (
                    <option key={p.id} value={p.id}>
                      {profileTitle(t, p)}
                    </option>
                  ))}
                </Select>
                <span className="w-44 text-xs text-nx-muted">
                  {linked ? t("linkAgents.linked") : tab ? t("linkAgents.willLink") : t("linkAgents.noTab", { index: i + 1 })}
                </span>
              </li>
            ))}
          </ul>
        )}
        <div>
          <Button variant="primary" onClick={() => void run()} disabled={busy || todo.length === 0} data-testid="link-agents-run">
            {t("linkAgents.run", { count: todo.length })}
          </Button>
        </div>
      </CardBody>
    </Card>
  );
}
