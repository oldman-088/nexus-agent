import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";
import { ErrorState, LoadingRows } from "@/components/ui/States";
import { useAgent } from "../backend/api/queries";
import { useSession } from "../backend/store/session";
import { AgentForm } from "./components/AgentForm";
import { PolicyPanel } from "./components/PolicyPanel";
import { VersionHistory } from "./components/VersionHistory";

export function AgentEditPage() {
  const { t } = useTranslation();
  const { id } = useParams();
  const agent = useAgent(id);
  const canWrite = useSession((s) => s.can("agents:write"));
  const isNew = id === undefined;

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6">
      <header>
        <Link to="/agents" className="text-sm text-nx-accent hover:underline">
          {t("agents.backToList")}
        </Link>
        <h1 className="mt-1 text-2xl font-semibold">{isNew ? t("agents.new") : (agent.data?.name ?? t("common.loading"))}</h1>
        {agent.data ? <p className="text-sm text-nx-muted">{t("agents.currentVersion", { version: agent.data.current_version })}</p> : null}
      </header>
      {isNew ? (
        <AgentForm />
      ) : agent.isPending ? (
        <LoadingRows />
      ) : agent.isError ? (
        <ErrorState message={t("agents.notFound")} />
      ) : (
        <>
          {canWrite ? <AgentForm key={agent.data.current_version} agent={agent.data} /> : <p className="text-sm text-nx-muted">{t("agents.readOnly")}</p>}
          <PolicyPanel key={agent.data.current_version} agent={agent.data} />
          <VersionHistory agentId={agent.data.id} />
        </>
      )}
    </div>
  );
}
