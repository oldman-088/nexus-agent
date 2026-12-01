import { useTranslation } from "react-i18next";
import { Ltr } from "@/components/ui/Ltr";
import { Robot } from "./Robot";
import type { Station } from "./stations";

/** One crew station: robot, name and role, the task and branch it works on, and a mini-screen of its live output. */
export function StationCard({ s, onFocus, large = false }: { s: Station; onFocus(id: string): void; large?: boolean }) {
  const { t } = useTranslation();
  return (
    <button
      type="button"
      onClick={() => onFocus(s.agentId)}
      data-testid="station"
      data-agent={s.agentId}
      data-state={s.state}
      data-role={s.role}
      aria-label={t("bridge.stationLabel", { name: s.name, state: t(`bridge.state.${s.state}`) })}
      className="flex w-full flex-col items-center gap-2 rounded-nx-lg border border-nx-border bg-nx-surface/80 p-3 text-center backdrop-blur hover:border-nx-accent"
    >
      <Robot color={s.color} state={s.state} size={large ? 120 : 88} />
      <span className="nx-display text-sm font-semibold" style={{ color: s.color }}>{s.name}</span>
      <span className="text-xs text-nx-muted"><Ltr mono={false}>{s.roleName}</Ltr> · <span data-testid="station-state">{t(`bridge.state.${s.state}`)}</span></span>
      <div className="nx-screen w-full p-2" aria-hidden={s.lines.length === 0}>
        <div className="mb-1 flex items-center justify-between gap-2 text-nx-muted">
          <span className="truncate">{s.taskKey ? <Ltr mono={false}>{s.taskKey}</Ltr> : "—"}</span>
          <span className="truncate">{s.branch ? <Ltr mono={false}>{s.branch}</Ltr> : null}{s.prNumber ? <span> · PR #{s.prNumber}</span> : null}</span>
        </div>
        <pre className="h-24 overflow-hidden whitespace-pre-wrap break-all text-nx-success" data-testid="station-screen">{s.lines.length ? s.lines.join("\n") : t("bridge.screenIdle")}</pre>
      </div>
      {s.taskTitle ? <span className="line-clamp-2 text-xs" dir="auto">{s.taskTitle}</span> : null}
    </button>
  );
}
