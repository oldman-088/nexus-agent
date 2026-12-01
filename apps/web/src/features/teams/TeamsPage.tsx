import { Pencil, Plus, Trash2, Zap } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody } from "@/components/ui/Card";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { ApiError } from "../backend/api/client";
import { useAgents } from "../backend/api/queries";
import { useDeleteTeam, useTeams } from "../backend/api/teamQueries";
import type { Team } from "../backend/api/teamSchemas";
import { useSession } from "../backend/store/session";
import { QuickTeamDialog } from "./QuickTeamDialog";
import { TeamDialog } from "./TeamDialog";
import { readiness } from "./readiness";

export function TeamsPage() {
  const { t } = useTranslation();
  const teams = useTeams();
  const agents = useAgents();
  const del = useDeleteTeam();
  const canWrite = useSession((s) => s.can("agents:write"));
  const [editing, setEditing] = useState<Team | "new" | null>(null);
  const [quick, setQuick] = useState(false);

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{t("teams.title")}</h1>
          <p className="mt-1 text-sm text-nx-muted">{t("teams.subtitle")}</p>
        </div>
        {canWrite ? (
          <div className="flex flex-wrap gap-2">
          <Button onClick={() => setQuick(true)} data-testid="quick-team-open">
            <Zap className="size-4" aria-hidden="true" />
            {t("quickTeam.open")}
          </Button>
          <Button variant="primary" onClick={() => setEditing("new")} disabled={(agents.data ?? []).length === 0} data-testid="new-team">
            <Plus className="size-4" aria-hidden="true" />
            {t("teams.new")}
          </Button>
          </div>
        ) : null}
      </header>
      {(agents.data ?? []).length === 0 && !agents.isPending ? <p className="text-sm text-nx-warning">{t("teams.needAgents")}</p> : null}
      {teams.isPending ? (
        <LoadingRows />
      ) : teams.isError ? (
        <ErrorState message={t("errors.generic")} onRetry={() => void teams.refetch()} />
      ) : teams.data.length === 0 ? (
        <EmptyState title={t("teams.emptyTitle")} description={t("teams.emptyHelp")} />
      ) : (
        <ul className="grid gap-3 md:grid-cols-2" data-testid="team-list">
          {teams.data.map((team) => {
            const ready = readiness(team.members);
            return (
              <li key={team.id}>
                <Card>
                  <CardBody className="flex flex-col gap-3">
                    <div className="flex flex-wrap items-center gap-2">
                      <h2 className="font-semibold">{team.name}</h2>
                      <Badge tone="info">{t(`teams.pattern.${team.pattern}`)}</Badge>
                      <Badge tone={ready.ok ? "success" : "warning"}>{ready.ok ? t("teams.ready") : t("teams.notReady")}</Badge>
                    </div>
                    {team.description ? <p className="text-sm text-nx-muted">{team.description}</p> : null}
                    <ul className="flex flex-wrap gap-2">
                      {team.members.map((m) => (
                        <li key={m.id} className="flex items-center gap-2 rounded-nx-md bg-nx-surface-2 px-2 py-1 text-xs">
                          <span aria-hidden="true" className="size-2.5 rounded-full" style={{ backgroundColor: m.avatar_color }} />
                          {m.agent_name}
                          <span className="text-nx-muted">· {m.role}</span>
                        </li>
                      ))}
                    </ul>
                    {canWrite ? (
                      <div className="flex gap-2">
                        <Button size="sm" onClick={() => setEditing(team)}>
                          <Pencil className="size-3.5" aria-hidden="true" />
                          {t("teams.edit")}
                        </Button>
                        <Button
                          size="sm"
                          variant="ghost"
                          aria-label={t("teams.delete", { name: team.name })}
                          onClick={() =>
                            window.confirm(t("teams.deleteConfirm", { name: team.name })) &&
                            del.mutate(team.id, { onError: (e) => toast("danger", e instanceof ApiError ? t(`teams.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic")) })
                          }
                        >
                          <Trash2 className="size-3.5" aria-hidden="true" />
                        </Button>
                      </div>
                    ) : null}
                  </CardBody>
                </Card>
              </li>
            );
          })}
        </ul>
      )}
      {quick ? <QuickTeamDialog onClose={() => setQuick(false)} /> : null}
      {editing ? <TeamDialog team={editing === "new" ? undefined : editing} onClose={() => setEditing(null)} /> : null}
    </div>
  );
}
