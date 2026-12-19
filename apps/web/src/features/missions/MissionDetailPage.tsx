import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams, useSearchParams } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { ErrorState, LoadingRows } from "@/components/ui/States";
import { Tabs } from "@/components/ui/Tabs";
import { formatDateTime } from "@/lib/format";
import { useMission, useTeams } from "../backend/api/teamQueries";
import { AgentFlow } from "../flow/AgentFlow";
import { PrDialog } from "../prs/PrDialog";
import { PrTable } from "../prs/PrTable";
import { Kanban } from "./Kanban";
import { MessagesList } from "./MessagesList";
import { DeliverablesTab } from "./DeliverablesTab";
import { SquadsTab } from "./SquadsTab";
import { MissionControls } from "./MissionControls";
import { FormationCard } from "./FormationCard";
import { RecoveryPanel } from "./RecoveryPanel";
import { TaskDrawer } from "./TaskDrawer";
import { TaskGraph } from "./TaskGraph";
import { MISSION_TONE } from "./statusTone";

export function MissionDetailPage() {
  const { t } = useTranslation();
  const { id } = useParams();
  const [params, setParams] = useSearchParams();
  const detail = useMission(id);
  const teams = useTeams();
  const [task, setTask] = useState<string | null>(null);
  const [pr, setPr] = useState<string | null>(null);
  if (detail.isPending) return <LoadingRows />;
  if (detail.isError) return <ErrorState message={t("missions.notFound")} />;
  const { mission, tasks, pull_requests: prs } = detail.data;
  const members = teams.data?.find((x) => x.id === mission.team_id)?.members ?? [];
  const tab = params.get("tab") ?? "overview";
  const selected = tasks.find((x) => x.id === task);

  const tabs = [
    {
      id: "overview",
      label: t("missions.tab.overview"),
      content: (
        <div className="flex flex-col gap-4">
          <Card>
            <CardHeader title={t("missions.objective")} />
            <CardBody className="flex flex-col gap-3">
              <p className="whitespace-pre-wrap" dir="auto">{mission.objective}</p>
              {mission.summary ? <p className="rounded-nx-md bg-nx-success-bg p-3 text-sm text-nx-success" data-testid="mission-summary" dir="auto">{mission.summary}</p> : null}
              <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm md:grid-cols-4">
                <dt className="text-nx-muted">{t("missions.team")}</dt><dd>{detail.data.team?.name} ({t(`teams.pattern.${detail.data.team?.pattern ?? "hierarchical"}`)})</dd>
                <dt className="text-nx-muted">{t("missions.planRevision")}</dt><dd>{mission.plan_revision}</dd>
                <dt className="text-nx-muted">{t("missions.replans")}</dt><dd>{mission.replans}</dd>
                <dt className="text-nx-muted">{t("missions.created")}</dt><dd>{formatDateTime(mission.created_at)}</dd>
              </dl>
            </CardBody>
          </Card>
          <FormationCard formed={mission.formed} />
          <RecoveryPanel records={detail.data.recovery ?? []} tasks={tasks} />
          <MissionControls mission={mission} schedule={detail.data.schedule} />
        </div>
      ),
    },
    { id: "tasks", label: t("missions.tab.tasks"), content: tasks.length === 0 ? <p className="text-sm text-nx-muted">{t("missions.noTasks")}</p> : <TaskGraph tasks={tasks} onSelect={setTask} /> },
    { id: "board", label: t("missions.tab.board"), content: <Kanban tasks={tasks} members={members} prs={prs} onSelect={setTask} /> },
    { id: "prs", label: t("missions.tab.prs", { count: prs.length }), content: prs.length === 0 ? <p className="text-sm text-nx-muted">{t("prs.emptyHelp")}</p> : <PrTable prs={prs} onOpen={setPr} /> },
    { id: "deliverables", label: t("deliverables.tab"), content: <DeliverablesTab missionId={mission.id} /> },
    { id: "squads", label: t("squads.tab"), content: <SquadsTab missionId={mission.id} /> },
    { id: "flow", label: t("missions.tab.flow"), content: <AgentFlow mission={mission} members={members} /> },
    { id: "messages", label: t("missions.tab.messages"), content: <MessagesList missionId={mission.id} members={members} /> },
  ];

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-5">
      <header className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <Link to="/missions" className="text-sm text-nx-accent hover:underline">{t("missions.back")}</Link>
          <h1 className="mt-1 truncate text-2xl font-semibold" dir="auto" data-testid="mission-heading">{mission.title}</h1>
          <p className="text-xs text-nx-muted"><Ltr>{mission.id}</Ltr></p>
        </div>
        <Badge tone={MISSION_TONE[mission.status]}><span data-testid="mission-status" data-status={mission.status}>{t(`missions.status.${mission.status}`)}</span></Badge>
        <Link to={`/bridge?mission=${mission.id}`} className="text-sm text-nx-accent underline">{t("missions.openBridge")}</Link>
        {mission.run_id ? <Link to={`/runs/${mission.run_id}`} className="text-sm text-nx-accent underline">{t("missions.timeline")}</Link> : null}
      </header>
      <Tabs tabs={tabs} value={tab} onValueChange={(v) => setParams({ tab: v })} label={t("missions.tabs")} />
      {selected ? <TaskDrawer task={selected} missionId={mission.id} runId={mission.run_id ?? null} members={members} pullRequests={prs} onClose={() => setTask(null)} /> : null}
      {pr ? <PrDialog id={pr} onClose={() => setPr(null)} /> : null}
    </div>
  );
}
