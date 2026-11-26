import { Copy, Pencil, Plus, Power, Trash2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody } from "@/components/ui/Card";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { useAgentAction, useAgents, useConnections } from "../backend/api/queries";
import { useSession } from "../backend/store/session";
import { formatRelative } from "@/lib/format";

export function AgentsPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const agents = useAgents();
  const connections = useConnections();
  const act = useAgentAction();
  const canWrite = useSession((s) => s.can("agents:write"));
  const connName = (id: string | null): string => connections.data?.connections.find((c) => c.id === id)?.name ?? t("agents.noConnection");

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{t("agents.title")}</h1>
          <p className="mt-1 text-sm text-nx-muted">{t("agents.subtitle")}</p>
        </div>
        {canWrite ? (
          <Button variant="primary" onClick={() => void navigate("/agents/new")} data-testid="new-agent">
            <Plus className="size-4" aria-hidden="true" />
            {t("agents.new")}
          </Button>
        ) : null}
      </header>
      {agents.isPending ? (
        <LoadingRows />
      ) : agents.isError ? (
        <ErrorState message={t("errors.generic")} onRetry={() => void agents.refetch()} />
      ) : agents.data.length === 0 ? (
        <EmptyState
          title={t("agents.emptyTitle")}
          description={t("agents.emptyHelp")}
          action={canWrite ? <Button variant="primary" onClick={() => void navigate("/agents/new")}>{t("agents.new")}</Button> : undefined}
        />
      ) : (
        <ul className="grid gap-3 md:grid-cols-2" data-testid="agent-list">
          {agents.data.map((a) => (
            <li key={a.id}>
              <Card>
                <CardBody className="flex flex-col gap-3">
                  <div className="flex items-start gap-3">
                    <span aria-hidden="true" className="mt-1 size-3 shrink-0 rounded-full" style={{ backgroundColor: a.avatar_color }} />
                    <div className="min-w-0 flex-1">
                      <Link to={`/agents/${a.id}`} className="font-semibold hover:underline">
                        {a.name}
                      </Link>
                      {a.description ? <p className="mt-0.5 line-clamp-2 text-sm text-nx-muted">{a.description}</p> : null}
                    </div>
                    <Badge tone={a.enabled ? "success" : "neutral"}>{a.enabled ? t("agents.enabled") : t("agents.disabled")}</Badge>
                  </div>
                  <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs text-nx-muted">
                    <dt>{t("agents.connection")}</dt>
                    <dd className="text-nx-text">{connName(a.spec.connection_id)}</dd>
                    <dt>{t("agents.version")}</dt>
                    <dd className="text-nx-text">v{a.current_version}</dd>
                    <dt>{t("agents.tools")}</dt>
                    <dd className="text-nx-text">{a.spec.tools.length}</dd>
                    <dt>{t("agents.updated")}</dt>
                    <dd className="text-nx-text">{formatRelative(a.updated_at)}</dd>
                  </dl>
                  <div className="flex flex-wrap gap-2">
                    <Button size="sm" onClick={() => void navigate(`/chat?agent=${a.id}`)} disabled={!a.enabled} data-testid={`chat-${a.name}`}>
                      {t("agents.chat")}
                    </Button>
                    {canWrite ? (
                      <>
                        <Button size="sm" variant="ghost" onClick={() => void navigate(`/agents/${a.id}`)} aria-label={t("agents.edit")}>
                          <Pencil className="size-3.5" aria-hidden="true" />
                        </Button>
                        <Button size="sm" variant="ghost" aria-label={t("agents.clone")} onClick={() => act.mutate({ id: a.id, action: "clone" }, { onSuccess: () => toast("success", t("agents.cloned")) })}>
                          <Copy className="size-3.5" aria-hidden="true" />
                        </Button>
                        <Button size="sm" variant="ghost" aria-label={a.enabled ? t("agents.disable") : t("agents.enable")} onClick={() => act.mutate({ id: a.id, action: a.enabled ? "disable" : "enable" })}>
                          <Power className="size-3.5" aria-hidden="true" />
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={t("agents.delete")}
                          onClick={() => window.confirm(t("agents.deleteConfirm", { name: a.name })) && act.mutate({ id: a.id, action: "delete" })}
                        >
                          <Trash2 className="size-3.5" aria-hidden="true" />
                        </Button>
                      </>
                    ) : null}
                  </div>
                </CardBody>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
