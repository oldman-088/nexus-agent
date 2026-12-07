import { useEffect, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useSearchParams } from "react-router";
import { cn } from "@/lib/cn";
import { Select } from "@/components/ui/Field";
import { LoadingRows } from "@/components/ui/States";
import { useAgents, useApprovals, useConnections, useRunEvents } from "../backend/api/queries";
import type { Approval } from "../backend/api/schemas";
import type { PullRequest, Task } from "../backend/api/teamSchemas";
import { useMission, useMissions, useTeams } from "../backend/api/teamQueries";
import { useLiveStreams } from "../chat/store/streams";
import { CommanderConsole } from "./CommanderConsole";
import { FocusDialog } from "./FocusDialog";
import { AgentWindows } from "./AgentWindows";
import { Hud } from "./Hud";
import { StationCard } from "./StationCard";
import { TaskTimeline } from "./TaskTimeline";
import { PHASES, derivePhase, deriveStations, liveTextByAgent, missionStart } from "./stations";
import { ACTIVE_MISSION } from "../missions/statusTone";

const NO_APPROVALS: Approval[] = [];
const NO_TASKS: Task[] = [];
const NO_PRS: PullRequest[] = [];

/** Command Bridge: the crew at their stations, live. Everything on screen comes from persisted data and live events. */
export function CommandBridgePage() {
  const { t } = useTranslation();
  const [params, setParams] = useSearchParams();
  const missions = useMissions();
  const teams = useTeams(true);
  const agents = useAgents();
  const conns = useConnections();
  const list = missions.data ?? [];
  const chosen = params.get("mission") ?? list.find((m) => ACTIVE_MISSION.has(m.status))?.id ?? list[0]?.id ?? null;
  const detail = useMission(chosen);
  const mission = detail.data?.mission;
  const events = useRunEvents(mission?.run_id ?? undefined).data ?? [];
  const approvals = useApprovals("pending").data ?? NO_APPROVALS;
  const streams = useLiveStreams((s) => s.messages);
  const [focus, setFocus] = useState<string | null>(null);
  const view = params.get("view") === "windows" ? "windows" : "robots";
  const setView = (v: "robots" | "windows"): void =>
    setParams((p) => {
      const next = new URLSearchParams(p);
      next.set("view", v);
      return next;
    });
  const [visible, setVisible] = useState(true);
  useEffect(() => {
    const on = (): void => setVisible(document.visibilityState === "visible");
    document.addEventListener("visibilitychange", on);
    return () => document.removeEventListener("visibilitychange", on);
  }, []);

  // A mission with an automatically formed team is monitored through that team, not the whole home team.
  const formedTeamId = typeof mission?.formed?.team_id === "string" ? mission.formed.team_id : null;
  const members = useMemo(() => teams.data?.find((x) => x.id === (formedTeamId ?? mission?.team_id))?.members ?? [], [teams.data, formedTeamId, mission?.team_id]);
  const pending = useMemo(() => approvals.filter((a) => a.run_id === mission?.run_id), [approvals, mission?.run_id]);
  const tasks = detail.data?.tasks ?? NO_TASKS;
  const prs = detail.data?.pull_requests ?? NO_PRS;
  const stations = useMemo(
    () => (mission ? deriveStations(members, mission, tasks, prs, pending, liveTextByAgent(streams, mission.run_id)) : []),
    [members, mission, tasks, prs, pending, streams],
  );
  const phase = mission ? derivePhase(mission, tasks, prs, pending) : "idle";
  const manager = stations.find((s) => s.role === "manager");
  const others = stations.filter((s) => s.role !== "manager");
  const memberConnections = members.map((m) => agents.data?.find((a) => a.id === m.agent_id)?.spec.connection_id ?? "").filter(Boolean);
  const focused = stations.find((s) => s.agentId === focus);

  const onboarding: Array<{ to: string; key: string }> = [];
  if ((conns.data?.connections.length ?? 0) === 0) onboarding.push({ to: "/connections", key: "bridge.needConnection" });
  if ((teams.data?.length ?? 0) === 0) onboarding.push({ to: "/teams", key: "bridge.needTeam" });
  if (list.length === 0) onboarding.push({ to: "/missions", key: "bridge.needMission" });

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-4">
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="nx-display text-2xl font-semibold">{t("bridge.title")}</h1>
          <p className="text-sm text-nx-muted">{t("bridge.subtitle")}</p>
        </div>
        {list.length > 0 ? (
          <Select aria-label={t("bridge.chooseMission")} className="max-w-72" value={chosen ?? ""} onChange={(e) =>
              setParams((p) => {
                const next = new URLSearchParams(p);
                next.set("mission", e.target.value);
                return next;
              })
            } data-testid="bridge-mission">
            {list.map((m) => <option key={m.id} value={m.id}>{m.title}</option>)}
          </Select>
        ) : null}
        <div role="radiogroup" aria-label={t("windows.view")} className="inline-flex rounded-nx-md border border-nx-border bg-nx-surface-2 p-0.5">
          {(["robots", "windows"] as const).map((v) => (
            <button
              key={v}
              type="button"
              role="radio"
              aria-checked={view === v}
              data-testid={`view-${v}`}
              onClick={() => setView(v)}
              className={cn("h-8 rounded-nx-sm px-3 text-sm", view === v ? "bg-nx-accent text-nx-on-accent" : "text-nx-muted hover:text-nx-text")}
            >
              {t(`windows.view_${v}`)}
            </button>
          ))}
        </div>
      </header>

      {onboarding.length > 0 ? (
        <nav aria-label={t("bridge.onboarding")} className="flex flex-wrap items-center gap-3 rounded-nx-lg border border-nx-info bg-nx-info-bg px-4 py-3 text-sm text-nx-info" data-testid="onboarding">
          <strong>{t("bridge.getStarted")}</strong>
          {onboarding.map((o) => <Link key={o.key} to={o.to} className="underline">{t(o.key)}</Link>)}
        </nav>
      ) : null}

      {!chosen || !mission ? (
        detail.isPending && chosen ? <LoadingRows /> : null
      ) : (
        <div className="nx-bridge overflow-hidden" data-active={visible ? "true" : "false"} data-testid="bridge" data-phase={phase}>
          <Hud mission={mission} members={members} connections={conns.data?.connections ?? []} memberConnections={memberConnections} start={missionStart(mission, events)} />
          <ol className="flex flex-wrap items-center justify-center gap-3 px-4 py-4" aria-label={t("bridge.phases")} data-testid="stage-lights">
            {PHASES.map((p) => (
              <li key={p} data-lit={phase === p ? "true" : "false"} aria-current={phase === p ? "step" : undefined}
                className={cn("nx-display rounded-nx-md border px-4 py-1.5 text-xs", phase === p ? "border-nx-accent bg-nx-accent text-nx-on-accent" : "border-nx-border text-nx-muted")}>
                {t(`bridge.phase.${p}`)}
              </li>
            ))}
            {phase === "done" ? <li className="nx-display rounded-nx-md border border-nx-success px-4 py-1.5 text-xs text-nx-success">{t("bridge.phase.done")}</li> : null}
          </ol>
          {view === "windows" ? (
            <AgentWindows stations={stations} events={events} onFocus={setFocus} />
          ) : (
          <div className="grid gap-4 p-4 md:grid-cols-[1fr_minmax(16rem,22rem)_1fr]">
            <div className="grid content-start gap-3 md:order-1">
              {others.filter((_s, i) => i % 2 === 0).map((s) => <StationCard key={s.agentId} s={s} onFocus={setFocus} />)}
            </div>
            <div className="relative md:order-2">
              <svg className="pointer-events-none absolute inset-0 m-auto hidden h-72 w-72 md:block" viewBox="0 0 200 200" aria-hidden="true">
                <ellipse className="nx-hologram" cx="100" cy="150" rx="80" ry="18" />
                <ellipse className="nx-hologram" cx="100" cy="150" rx="55" ry="12" />
              </svg>
              {manager ? <StationCard s={manager} onFocus={setFocus} large /> : null}
            </div>
            <div className="grid content-start gap-3 md:order-3">
              {others.filter((_s, i) => i % 2 === 1).map((s) => <StationCard key={s.agentId} s={s} onFocus={setFocus} />)}
            </div>
          </div>
          )}
          <TaskTimeline tasks={tasks} members={members} />
          <CommanderConsole mission={mission} pending={pending} />
        </div>
      )}
      {focused && mission ? <FocusDialog station={focused} mission={mission} onClose={() => setFocus(null)} /> : null}
    </div>
  );
}
