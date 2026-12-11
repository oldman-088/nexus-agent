import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Ltr } from "@/components/ui/Ltr";
import type { PullRequest, Task, TeamMember } from "../backend/api/teamSchemas";
import { TASK_TONE } from "./statusTone";

const COLUMNS: Array<{ id: string; match: (t: Task) => boolean }> = [
  { id: "waiting", match: (t) => t.status === "pending" },
  { id: "running", match: (t) => t.status === "running" },
  { id: "done", match: (t) => t.status === "completed" },
  { id: "attention", match: (t) => t.status === "failed" || t.status === "cancelled" || t.status === "unresolved" },
];

/** Kanban board of the mission's tasks. */
export function Kanban({ tasks, members, prs, onSelect }: { tasks: Task[]; members: TeamMember[]; prs: PullRequest[]; onSelect(id: string): void }) {
  const { t } = useTranslation();
  const name = (id: string | null): string => members.find((m) => m.agent_id === id)?.agent_name ?? "—";
  return (
    <div className="grid gap-3 md:grid-cols-4" data-testid="kanban">
      {COLUMNS.map((col) => {
        const items = tasks.filter(col.match);
        return (
          <section key={col.id} aria-labelledby={`col-${col.id}`} className="rounded-nx-lg bg-nx-surface-2 p-3" data-testid={`kanban-${col.id}`}>
            <h3 id={`col-${col.id}`} className="mb-2 flex items-center justify-between text-sm font-semibold">
              {t(`missions.column.${col.id}`)}
              <span className="text-xs text-nx-muted">{items.length}</span>
            </h3>
            <ul className="flex flex-col gap-2">
              {items.map((x) => {
                const pr = prs.find((p) => p.id === x.pr_id);
                return (
                  <li key={x.id}>
                    <button type="button" onClick={() => onSelect(x.id)} className="w-full rounded-nx-md border border-nx-border bg-nx-surface p-3 text-start hover:border-nx-accent" data-testid="kanban-card">
                      <span className="block text-sm font-medium" dir="auto">{x.title}</span>
                      <span className="mt-1 flex flex-wrap items-center gap-2 text-xs text-nx-muted">
                        <Ltr>{x.key}</Ltr>
                        <span>{name(x.assigned_agent_id)}</span>
                        {x.attempts > 1 ? <Badge tone="warning">{t("missions.attempt", { count: x.attempts })}</Badge> : null}
                        {pr ? <Badge tone={pr.status === "merged" ? "success" : "info"}>PR #{pr.number}</Badge> : null}
                        <Badge tone={TASK_TONE[x.status]}>{t(`missions.taskStatus.${x.status}`)}</Badge>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
    </div>
  );
}
