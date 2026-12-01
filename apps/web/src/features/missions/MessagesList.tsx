import { useTranslation } from "react-i18next";
import { EmptyState } from "@/components/ui/States";
import { formatDateTime } from "@/lib/format";
import { useBusMessages } from "../backend/api/teamQueries";
import type { TeamMember } from "../backend/api/teamSchemas";

/** The mission's message bus, oldest first (direct, topic and broadcast messages share a correlation id). */
export function MessagesList({ missionId, members }: { missionId: string; members: TeamMember[] }) {
  const { t } = useTranslation();
  const msgs = useBusMessages(missionId).data ?? [];
  const name = (id: string | null, user: string | null): string => (id ? (members.find((m) => m.agent_id === id)?.agent_name ?? id) : user ? t("missions.owner") : "—");
  if (msgs.length === 0) return <EmptyState title={t("missions.noMessages")} />;
  return (
    <ol className="flex flex-col gap-2" data-testid="messages">
      {msgs.map((m) => (
        <li key={m.id} className="rounded-nx-md border border-nx-border bg-nx-surface p-3 text-sm">
          <p className="mb-1 flex flex-wrap items-center gap-2 text-xs text-nx-muted">
            <strong className="text-nx-text">{name(m.sender_agent_id, m.sender_user_id)}</strong>
            <span aria-hidden="true">→</span>
            <span>{m.kind === "direct" ? name(m.recipient_agent_id, null) : m.kind === "topic" ? t("missions.topic") : t("missions.everyone")}</span>
            <span className="ms-auto">{formatDateTime(m.created_at)}</span>
          </p>
          <p dir="auto">{m.content}</p>
        </li>
      ))}
    </ol>
  );
}
