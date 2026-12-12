import { useQueryClient } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { useSearchParams } from "react-router";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { ApiError } from "../backend/api/client";
import { exportConversation, useAgents, useConversation, useCreateConversation, useRunAction, useSendMessage, useSetAutoDelegate } from "../backend/api/queries";
import { useConversationMissions, useCreateMission, useTeams } from "../backend/api/teamQueries";
import { useSession } from "../backend/store/session";
import { readiness } from "../teams/readiness";
import { useSocketStatus } from "../events/useEventSocket";
import { Composer } from "./components/Composer";
import { ConversationList } from "./components/ConversationList";
import { MissionBlock } from "./components/MissionBlock";
import { RunBlock } from "./components/RunBlock";
import { useLiveStreams } from "./store/streams";
import { Onboarding } from "@/features/onboarding/Tour";

const BUSY = new Set(["queued", "running", "waiting_approval", "paused"]);

function download(name: string, data: unknown): void {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  URL.revokeObjectURL(url);
}

export function ChatPage() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const agents = useAgents();
  const agentId = params.get("agent") ?? agents.data?.find((a) => a.enabled)?.id ?? null;
  const convId = params.get("c");
  const conv = useConversation(convId);
  const create = useCreateConversation();
  const send = useSendMessage();
  const setAuto = useSetAutoDelegate();
  const act = useRunAction();
  const socket = useSocketStatus((s) => s.status);
  const canChat = useSession((s) => s.can("chat:use"));
  const agent = agents.data?.find((a) => a.id === (conv.data?.conversation.agent_id ?? agentId));
  const teams = useTeams();
  const createMission = useCreateMission();
  const missions = useConversationMissions(convId);
  const managedTeam = agent ? teams.data?.find((x) => readiness(x.members).ok && x.members.some((m) => m.role === "manager" && m.agent_id === agent.id)) : undefined;
  const scroller = useRef<HTMLDivElement>(null);
  const liveLen = useLiveStreams((s) => Object.values(s.messages).reduce((n, m) => n + m.text.length, 0));
  const active = conv.data?.active_run ?? null;
  const busy = active !== null && BUSY.has(active.status);

  // Stick to the bottom while the conversation grows.
  const size = (conv.data?.messages.length ?? 0) + (conv.data?.runs.length ?? 0) + liveLen;
  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTo({ top: el.scrollHeight });
  }, [size, active?.status]);

  const open = (id: string | null, agent: string | null = agentId): void => {
    const next = new URLSearchParams();
    if (agent) next.set("agent", agent);
    if (id) next.set("c", id);
    setParams(next);
  };

  const onSend = async (text: string): Promise<void> => {
    try {
      let id = convId;
      if (!id) {
        if (!agentId) return;
        id = (await create.mutateAsync(agentId)).id;
        open(id, agentId);
      }
      const { delegation } = await send.mutateAsync({ conversationId: id, text });
      void qc.invalidateQueries({ queryKey: ["conversation", id] });
      if (delegation) void qc.invalidateQueries({ queryKey: ["missions", "conversation", id] }); // the manager started a mission
    } catch (e) {
      toast("danger", e instanceof ApiError ? t(`chat.sendErrors.${e.code}`, { defaultValue: e.message }) : t("errors.generic"));
    }
  };

  const onDelegate = async (text: string): Promise<void> => {
    if (!managedTeam) return;
    try {
      // The mission belongs to this conversation: its progress and final report appear right here.
      let id = convId;
      if (!id) {
        if (!agentId) return;
        id = (await create.mutateAsync(agentId)).id;
        open(id, agentId);
      }
      const title = text.replace(/\s+/g, " ").slice(0, 80);
      await createMission.mutateAsync({ team_id: managedTeam.id, title, objective: text, auto_approve_plan: false, formation: "auto", conversation_id: id });
      void qc.invalidateQueries({ queryKey: ["conversation", id] });
    } catch (e) {
      toast("danger", e instanceof ApiError ? t(`missions.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic"));
    }
  };

  const runs = conv.data?.runs ?? [];
  // Chat turns and missions in the order they happened.
  const thread = [
    ...runs.map((run) => ({ kind: "run" as const, at: run.created_at, run })),
    ...(missions.data ?? []).map((mission) => ({ kind: "mission" as const, at: mission.created_at, mission })),
  ].sort((a, b) => a.at - b.at);
  const msgs = conv.data?.messages ?? [];

  return (
    <div className="mx-auto flex h-[calc(100vh-9rem)] min-h-[28rem] max-w-6xl flex-col gap-4 md:flex-row">
      <ConversationList agentId={agentId} activeId={convId} onAgent={(id) => open(null, id)} onOpen={(id) => open(id)} onNew={() => open(null)} />
      <section className="flex min-h-0 min-w-0 flex-1 flex-col rounded-nx-lg border border-nx-border bg-nx-bg" aria-label={t("chat.thread")}>
        <header className="flex flex-wrap items-center gap-3 border-b border-nx-border px-4 py-2">
          <span aria-hidden="true" className="size-3 rounded-full" style={{ backgroundColor: agent?.avatar_color }} />
          <h1 className="text-base font-semibold" dir="auto">{conv.data?.conversation.title || agent?.name || t("chat.title")}</h1>
          {socket !== "open" ? <span className="text-xs text-nx-warning" role="status">{t("chat.liveOffline")}</span> : null}
          {convId && managedTeam ? (
            <label className="ms-auto flex cursor-pointer items-center gap-2 text-xs text-nx-text-muted" title={t("chat.autoDelegateHelp")}>
              <input
                type="checkbox"
                data-testid="auto-delegate"
                checked={conv.data?.conversation.settings.auto_delegate ?? false}
                disabled={setAuto.isPending}
                onChange={(e) => setAuto.mutate({ conversationId: convId, on: e.target.checked })}
              />
              {t("chat.autoDelegate")}
            </label>
          ) : null}
          {convId ? (
            <Button size="sm" variant="ghost" className={managedTeam ? "" : "ms-auto"} onClick={() => void exportConversation(convId).then((d) => download(`conversation-${convId}.json`, d))}>
              <Download className="size-4" aria-hidden="true" />
              {t("chat.export")}
            </Button>
          ) : null}
        </header>
        {/* Home is this page: a first visit is offered the tour here, as on the command centre. */}
        <div className="flex flex-col px-4 pt-2 empty:hidden">
          <Onboarding />
        </div>
        <div ref={scroller} className="min-h-0 flex-1 overflow-auto p-4" data-testid="thread">
          {!convId && !agentId ? (
            <EmptyState title={t("chat.noAgentTitle")} description={t("chat.noAgentHelp")} />
          ) : !convId ? (
            <EmptyState title={t("chat.startTitle", { name: agent?.name ?? "" })} description={t("chat.startHelp")} />
          ) : conv.isPending ? (
            <LoadingRows />
          ) : conv.isError ? (
            <ErrorState message={t("chat.loadError")} onRetry={() => void conv.refetch()} />
          ) : (
            <div className="flex flex-col gap-6">
              {thread.map((item) =>
                item.kind === "run" ? (
                  <RunBlock
                    key={item.run.id}
                    run={item.run}
                    user={msgs.find((m) => m.run_id === item.run.id && m.role === "user")}
                    answer={msgs.find((m) => m.run_id === item.run.id && m.role === "assistant")}
                  />
                ) : (
                  <MissionBlock key={item.mission.id} missionId={item.mission.id} />
                ),
              )}
            </div>
          )}
        </div>
        <Composer disabled={!canChat || !agent || (convId !== null && conv.isPending)} busy={busy} onSend={onSend} onDelegate={managedTeam ? onDelegate : undefined} onStop={() => active && act.mutate({ id: active.id, action: "cancel" })} />
      </section>
    </div>
  );
}
