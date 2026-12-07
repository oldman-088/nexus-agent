import { CheckCircle2, CircleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/States";
import { useBrowserProfiles } from "@/features/bridge/api/queries";
import { useAgents, useConnections } from "@/features/backend/api/queries";

/** For each agent: has it a connection, is that connection on, and is its browser tab still open in a profile? */
export function ReadinessCard() {
  const { t } = useTranslation();
  const agents = useAgents().data ?? [];
  const connections = useConnections().data?.connections ?? [];
  const profiles = useBrowserProfiles().data?.profiles ?? [];

  const rows = agents.map((a) => {
    const conn = connections.find((c) => c.id === a.spec.connection_id);
    const tabId = typeof conn?.config.tab_id === "string" ? conn.config.tab_id : "";
    const profile = tabId ? profiles.find((p) => p.tab_ids.includes(tabId)) : undefined;
    const problem = !conn ? "noConnection" : !conn.enabled ? "connectionOff" : !profile ? "noTab" : !a.enabled ? "agentOff" : null;
    return { agent: a, profile, problem };
  });

  return (
    <Card aria-labelledby="readiness-title">
      <CardHeader id="readiness-title" title={t("readiness.title")} description={t("readiness.description")} />
      <CardBody>
        {rows.length === 0 ? (
          <EmptyState title={t("readiness.empty")} />
        ) : (
          <ul className="flex flex-col divide-y divide-nx-border" data-testid="readiness-list">
            {rows.map(({ agent, profile, problem }) => (
              <li key={agent.id} className="flex items-center gap-3 py-2 text-sm">
                {problem === null ? (
                  <CheckCircle2 className="size-4 text-nx-success" aria-hidden="true" />
                ) : (
                  <CircleAlert className="size-4 text-nx-warning" aria-hidden="true" />
                )}
                <span className="min-w-0 flex-1 truncate font-medium">{agent.name}</span>
                <span className="text-xs text-nx-muted">
                  {problem === null ? t("readiness.ok", { profile: profile?.name ?? "" }) : t(`readiness.${problem}`)}
                </span>
              </li>
            ))}
          </ul>
        )}
      </CardBody>
    </Card>
  );
}
