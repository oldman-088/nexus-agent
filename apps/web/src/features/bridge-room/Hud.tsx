import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { Badge, type Tone } from "@/components/ui/Badge";
import { formatNumber } from "@/lib/format";
import { useConnectionStatus } from "../backend/api/queries";
import type { Connection } from "../backend/api/schemas";
import type { Mission, TeamMember } from "../backend/api/teamSchemas";
import { type SocketStatus, useSocketStatus } from "../events/useEventSocket";

const HEALTH: Record<string, Tone> = { ok: "success", busy: "info", waiting_for_user: "warning", degraded: "warning", unavailable: "danger", not_configured: "neutral" };
const SOCKET: Record<SocketStatus, Tone> = { open: "success", connecting: "warning", closed: "danger", idle: "neutral" };

function KindChip({ conn }: { conn: Connection }) {
  const { t } = useTranslation();
  const st = useConnectionStatus(conn.id).data;
  return <Badge tone={HEALTH[st?.health.state ?? "not_configured"] ?? "neutral"}>{t(`platform.kind.${conn.kind}`)}: {t(`platform.health.${st?.health.state ?? "not_configured"}`)}</Badge>;
}

/** Elapsed time that stops counting while the page is hidden or the mission is not running. */
function useElapsed(start: number | null, running: boolean): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!running) return;
    const id = setInterval(() => document.visibilityState === "visible" && setNow(Date.now()), 1000);
    return () => clearInterval(id);
  }, [running]);
  return start ? Math.max(0, Math.floor(now / 1000 - start)) : 0;
}

const clock = (s: number): string => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

export function Hud({ mission, members, connections, memberConnections, start }: { mission: Mission; members: TeamMember[]; connections: Connection[]; memberConnections: string[]; start: number | null }) {
  const { t } = useTranslation();
  const socket = useSocketStatus((s) => s.status);
  const running = mission.status === "running" || mission.status === "planning" || mission.status === "aggregating";
  const elapsed = useElapsed(start, running);
  const used = connections.filter((c) => memberConnections.includes(c.id));
  return (
    <ul className="flex flex-wrap items-center gap-2 px-4 pt-3" aria-label={t("bridge.hud")} data-testid="hud">
      <li><Badge tone="accent"><span className="nx-display" data-testid="hud-mission">{mission.title}</span></Badge></li>
      <li><Badge tone="info">{t("bridge.crewOnline", { online: formatNumber(members.length), total: formatNumber(members.length) })}</Badge></li>
      {used.map((c) => <li key={c.id}><KindChip conn={c} /></li>)}
      <li><Badge tone="neutral"><span className="nx-display" data-testid="hud-timer" dir="ltr">{clock(elapsed)}</span></Badge></li>
      <li><Badge tone={SOCKET[socket]}>{t(`bridge.stream.${socket}`)}</Badge></li>
    </ul>
  );
}
