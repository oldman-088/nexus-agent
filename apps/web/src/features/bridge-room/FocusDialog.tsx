import { ExternalLink, OctagonX } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { useAgents, useConnections } from "../backend/api/queries";
import { useMissionAction, useStopAgent } from "../backend/api/teamQueries";
import type { Mission } from "../backend/api/teamSchemas";
import { useSession } from "../backend/store/session";
import type { Station } from "./stations";

/** Focus view of one station: pause/resume the mission, stop this agent, reassign its task, open workspace or live browser. */
export function FocusDialog({ station, mission, onClose }: { station: Station; mission: Mission; onClose(): void }) {
  const { t } = useTranslation();
  const agents = useAgents().data ?? [];
  const conns = useConnections().data?.connections ?? [];
  const stop = useStopAgent();
  const act = useMissionAction(mission.id);
  const canWrite = useSession((s) => s.can("missions:write"));
  const canStop = useSession((s) => s.can("runs:cancel"));
  const agent = agents.find((a) => a.id === station.agentId);
  const conn = conns.find((c) => c.id === agent?.spec.connection_id);
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())} title={station.name} description={t(`bridge.state.${station.state}`)} size="md">
      <div className="flex flex-col gap-4 p-5 text-sm" data-testid="focus-dialog">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
          <dt className="text-nx-muted">{t("teams.role")}</dt><dd><Ltr>{station.roleName}</Ltr></dd>
          <dt className="text-nx-muted">{t("bridge.currentTask")}</dt><dd dir="auto">{station.taskTitle ?? "—"}</dd>
          <dt className="text-nx-muted">{t("bridge.branch")}</dt><dd>{station.branch ? <Ltr>{station.branch}</Ltr> : "—"}{station.prNumber ? ` · PR #${station.prNumber}` : ""}</dd>
          <dt className="text-nx-muted">{t("agents.connection")}</dt><dd>{conn ? <>{conn.name} <Badge tone="neutral">{t(`platform.kind.${conn.kind}`)}</Badge></> : "—"}</dd>
          <dt className="text-nx-muted">{t("bridge.usage")}</dt><dd>{t("bridge.usageNotReported")}</dd>
        </dl>
        <div className="flex flex-wrap gap-2">
          {canStop ? (
            <Button variant="danger" disabled={stop.isPending} data-testid="stop-agent"
              onClick={() => stop.mutate(station.agentId, { onSuccess: (r) => { toast("info", t("bridge.agentStopped", { count: r.tasks + r.runs })); onClose(); } })}>
              <OctagonX className="size-4" aria-hidden="true" />{t("bridge.stopAgent")}
            </Button>
          ) : null}
          {canWrite && (mission.status === "running" || mission.status === "running_with_blocked_tasks") ? <Button onClick={() => act.mutate({ action: "pause" })} data-testid="focus-pause">{t("missions.pause")}</Button> : null}
          {canWrite && mission.status === "paused" ? <Button variant="primary" onClick={() => act.mutate({ action: "resume" })} data-testid="focus-resume">{t("missions.resume")}</Button> : null}
          <Link to={`/missions/${mission.id}?tab=board`}><Button>{t("bridge.reassign")}</Button></Link>
          {mission.repo_path ? <a href={`vscode://file/${encodeURI(mission.repo_path)}`} className="inline-flex h-10 items-center gap-2 rounded-nx-md border border-nx-border bg-nx-surface-2 px-4 hover:bg-nx-surface-3"><ExternalLink className="size-4" aria-hidden="true" />{t("bridge.openWorkspace")}</a> : null}
          {conn?.kind === "browser_session" ? <Link to="/connections"><Button>{t("bridge.openLiveBrowser")}</Button></Link> : null}
        </div>
      </div>
    </Dialog>
  );
}
