import { CheckCircle2, Loader2, XCircle } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Ltr } from "@/components/ui/Ltr";
import { cn } from "@/lib/cn";
import type { EventWire } from "../backend/api/schemas";
import { type Activity, activityFor, tailText } from "./activity";
import type { Station, StationState } from "./stations";

const TONE: Record<StationState, Tone> = { idle: "neutral", thinking: "info", writing: "success", needs_human: "warning", done: "success" };
const COMPACT_ABOVE = 6;
const ORDER = { manager: 0, worker: 1, reviewer: 2 } as const;

function ActivityLine({ a }: { a: Activity }) {
  const { t } = useTranslation();
  const Icon = a.status === "running" ? Loader2 : a.status === "ok" ? CheckCircle2 : XCircle;
  const tone = a.status === "failed" ? "text-nx-danger" : a.status === "ok" ? "text-nx-success" : "text-nx-muted";
  return (
    <li className="flex items-center gap-2 text-xs" data-testid="activity" data-status={a.status}>
      <Icon className={cn("size-3.5 shrink-0", tone, a.status === "running" ? "animate-spin" : "")} aria-hidden="true" />
      <span className="min-w-0 flex-1 truncate">
        {a.code === "tool" ? <Ltr mono>{a.name}</Ltr> : t(`windows.act.${a.code}`)}
        {a.code !== "tool" && a.name ? <span className="text-nx-muted"> · {a.name}</span> : null}
      </span>
      {a.ms !== null ? <span className="text-nx-muted"><Ltr mono={false}>{a.ms} ms</Ltr></span> : null}
    </li>
  );
}

/** One agent's window: its state, its live text as it is written, and the tools it has called. */
function AgentWindow({ s, events, compact, onFocus }: { s: Station; events: EventWire[]; compact: boolean; onFocus(id: string): void }) {
  const { t } = useTranslation();
  const screen = useRef<HTMLPreElement>(null);
  const live = s.liveText;
  const acts = activityFor(events, s.agentId, compact ? 4 : 6);
  useEffect(() => {
    const el = screen.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [live]);
  return (
    <section
      className="flex min-w-0 flex-col overflow-hidden rounded-nx-lg border border-nx-border bg-nx-surface"
      style={{ borderTopColor: s.color, borderTopWidth: 3 }}
      aria-label={t("windows.label", { name: s.name })}
      data-testid="agent-window"
      data-agent={s.agentId}
      data-state={s.state}
    >
      <header className="flex flex-wrap items-center gap-2 border-b border-nx-border px-3 py-2">
        <span className="min-w-0 flex-1 truncate font-medium" style={{ color: s.color }}>{s.name}</span>
        <Badge tone="neutral"><Ltr mono={false}>{s.roleName}</Ltr></Badge>
        <Badge tone={TONE[s.state]}>{t(`bridge.state.${s.state}`)}</Badge>
      </header>
      <div className="flex items-center justify-between gap-2 px-3 pt-2 text-xs text-nx-muted">
        <span className="min-w-0 truncate" dir="auto">{s.taskTitle ?? t("windows.noTask")}</span>
        <span className="shrink-0">{s.taskKey ? <Ltr mono={false}>{s.taskKey}</Ltr> : null}{s.prNumber ? ` · PR #${s.prNumber}` : ""}</span>
      </div>
      <pre
        ref={screen}
        tabIndex={0}
        aria-label={t("windows.output", { name: s.name })}
        className={cn("nx-screen m-3 mb-2 overflow-y-auto whitespace-pre-wrap break-words p-2 text-nx-success", compact ? "h-28" : "h-44")}
        data-testid="window-output"
      >
        {live ? tailText(live) : t("windows.idle")}
      </pre>
      <ul className="flex flex-col gap-1 px-3 pb-2" aria-label={t("windows.activity")}>
        {acts.length === 0 ? <li className="text-xs text-nx-muted">{t("windows.noActivity")}</li> : acts.map((a) => <ActivityLine key={a.id} a={a} />)}
      </ul>
      <footer className="mt-auto flex justify-end border-t border-nx-border px-3 py-2">
        <Button size="sm" onClick={() => onFocus(s.agentId)} data-testid="window-details">{t("windows.details")}</Button>
      </footer>
    </section>
  );
}

/** A tidy grid of windows, one per manager, worker and reviewer, filling the width and shrinking when the team is large. */
export function AgentWindows({ stations, events, onFocus }: { stations: Station[]; events: EventWire[]; onFocus(id: string): void }) {
  const { t } = useTranslation();
  const [activeOnly, setActiveOnly] = useState(false);
  const shown = [...stations]
    .sort((a, b) => ORDER[a.role] - ORDER[b.role])
    .filter((s) => !activeOnly || (s.state !== "idle" && s.state !== "done"));
  const compact = stations.length > COMPACT_ABOVE;
  return (
    <div className="flex flex-col gap-3 p-4" data-testid="agent-windows">
      <label className="flex items-center gap-2 text-sm">
        <input type="checkbox" checked={activeOnly} onChange={(e) => setActiveOnly(e.target.checked)} data-testid="active-only" />
        {t("windows.activeOnly")}
        <span className="text-nx-muted">({t("windows.count", { shown: shown.length, total: stations.length })})</span>
      </label>
      {shown.length === 0 ? (
        <p className="text-sm text-nx-muted" role="status">{t("windows.none")}</p>
      ) : (
        <div className="grid gap-3 [grid-template-columns:repeat(auto-fit,minmax(min(100%,20rem),1fr))]">
          {shown.map((s) => <AgentWindow key={s.agentId} s={s} events={events} compact={compact} onFocus={onFocus} />)}
        </div>
      )}
    </div>
  );
}
