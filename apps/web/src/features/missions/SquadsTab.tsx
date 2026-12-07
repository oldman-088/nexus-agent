import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { api } from "@/features/backend/api/client";
import { useSession } from "@/features/backend/store/session";
import { TASK_TONE } from "./statusTone";

const Person = z.object({ agent_id: z.string(), name: z.string(), specialization: z.string(), skills: z.array(z.string()) });
export const SquadsSchema = z.object({
  squads: z.array(
    z.object({
      leader: Person,
      members: z.array(Person.extend({ role: z.string(), tasks: z.array(z.object({ id: z.string(), key: z.string(), title: z.string(), status: z.string() })) })),
      directives: z.array(z.object({ task_key: z.string(), text: z.string() })),
      support_requests: z.array(z.object({ task_key: z.string(), text: z.string() })),
      stuck: z.array(z.object({ task_key: z.string(), status: z.string(), attempts: z.number() })),
      report: z.string().nullable().optional(),
    }),
  ),
});

/** The team leaders of a mission: who leads whom, what each member was given, where it got stuck, and the report. */
export function SquadsTab({ missionId }: { missionId: string }) {
  const { t } = useTranslation();
  const signedIn = useSession((s) => s.phase === "signed_in");
  const q = useQuery({ queryKey: ["mission", missionId, "squads"], queryFn: () => api(`/missions/${missionId}/squads`, SquadsSchema), enabled: signedIn, refetchInterval: 5000 });
  if (q.isPending) return null;
  const squads = q.data?.squads ?? [];
  if (squads.length === 0) return <p className="text-sm text-nx-muted" data-testid="no-squads">{t("squads.none")}</p>;
  return (
    <div className="flex flex-col gap-4" data-testid="squads">
      {squads.map((s) => (
        <Card key={s.leader.agent_id}>
          <CardHeader title={`${t("squads.leader")}: ${s.leader.name}`} description={s.leader.specialization || undefined} />
          <CardBody className="flex flex-col gap-4">
            <section aria-label={t("squads.members")}>
              <h3 className="mb-1 text-sm font-semibold">{t("squads.members")}</h3>
              <ul className="flex flex-col gap-2">
                {s.members.map((m) => (
                  <li key={m.agent_id} className="rounded-nx-md border border-nx-border p-2 text-sm">
                    <span className="font-medium" dir="auto">{m.name}</span> <span className="text-nx-muted">({m.role}{m.specialization ? ` · ${m.specialization}` : ""})</span>
                    {m.skills.length ? <span className="ms-2 text-xs text-nx-muted" dir="auto">{m.skills.join("، ")}</span> : null}
                    <div className="mt-1 flex flex-wrap gap-1">
                      {m.tasks.length === 0 ? <span className="text-xs text-nx-muted">{t("squads.noTasks")}</span> : m.tasks.map((x) => <Badge key={x.id} tone={(TASK_TONE as Record<string, Tone>)[x.status] ?? "neutral"}>{x.key} · {x.status}</Badge>)}
                    </div>
                  </li>
                ))}
              </ul>
            </section>
            <section aria-label={t("squads.directives")}>
              <h3 className="mb-1 text-sm font-semibold">{t("squads.directives")}</h3>
              {s.directives.length === 0 ? <p className="text-xs text-nx-muted">{t("squads.noDirectives")}</p> : (
                <ul className="flex flex-col gap-1 text-sm">{s.directives.map((d, i) => <li key={i} dir="auto"><Badge>{d.task_key}</Badge> {d.text}</li>)}</ul>
              )}
            </section>
            <section aria-label={t("squads.trouble")}>
              <h3 className="mb-1 text-sm font-semibold">{t("squads.trouble")}</h3>
              {s.stuck.length === 0 && s.support_requests.length === 0 ? <p className="text-xs text-nx-muted">{t("squads.noTrouble")}</p> : null}
              {s.stuck.map((x) => <p key={x.task_key} className="text-sm"><Badge tone="warning">{x.task_key}</Badge> {x.status} · {t("squads.attempts", { count: x.attempts })}</p>)}
              {s.support_requests.map((x, i) => <p key={i} className="mt-1 rounded-nx-md bg-nx-warning-bg p-2 text-sm" dir="auto"><b>{t("squads.support")} {x.task_key}:</b> {x.text}</p>)}
            </section>
            <section aria-label={t("squads.report")}>
              <h3 className="mb-1 text-sm font-semibold">{t("squads.report")}</h3>
              {s.report ? <p className="whitespace-pre-wrap rounded-nx-md bg-nx-surface-2 p-3 text-sm" dir="auto" data-testid="squad-report">{s.report}</p> : <p className="text-xs text-nx-muted">{t("squads.noReport")}</p>}
            </section>
          </CardBody>
        </Card>
      ))}
    </div>
  );
}
