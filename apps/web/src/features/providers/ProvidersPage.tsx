import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw } from "lucide-react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody } from "@/components/ui/Card";
import { api } from "@/features/backend/api/client";
import { useSession } from "@/features/backend/store/session";

const Ref = z.object({ id: z.string(), name: z.string() }).passthrough();
export const ProviderSchema = z.object({
  id: z.string(),
  name: z.string(),
  kind: z.string(),
  group: z.enum(["local", "api", "browser_bridge", "other"]),
  provider: z.string(),
  model: z.string().nullable().optional(),
  enabled: z.boolean(),
  state: z.string(),
  detail: z.string().nullable().optional(),
  last_check_at: z.number().nullable(),
  last_ok_at: z.number().nullable(),
  latency_ms: z.number().nullable(),
  agents: z.array(Ref),
  fallback_for: z.array(Ref),
  alternatives: z.array(z.object({ id: z.string(), name: z.string(), state: z.string() })),
  worked: z.object({ successes: z.number(), last_success_at: z.number().nullable() }),
  is_mock: z.boolean().default(false),
  last_check_age_s: z.number().nullable().default(null),
  stale: z.boolean().default(true),
  simulated: z.object({ successes: z.number(), last_success_at: z.number().nullable() }).default({ successes: 0, last_success_at: null }),
});
export type ProviderRow = z.infer<typeof ProviderSchema>;
const Overview = z.object({ connections: z.array(ProviderSchema) });

/** Reachable (a health check answered) and worked (a real run or mission call answered) are shown separately. */
export const STATE_TONE: Record<string, "success" | "danger" | "warning" | "neutral"> = {
  connected: "success",
  offline: "danger",
  error: "danger",
  needs_user: "warning",
  not_configured: "warning",
  untested: "neutral",
};

const GROUPS = ["local", "api", "browser_bridge", "other"] as const;

export function ageLabel(seconds: number | null, never: string): string {
  if (seconds === null) return never;
  if (seconds < 90) return `${seconds}s`;
  if (seconds < 5400) return `${Math.round(seconds / 60)}m`;
  if (seconds < 172800) return `${Math.round(seconds / 3600)}h`;
  return `${Math.round(seconds / 86400)}d`;
}

function when(ts: number | null, never: string): string {
  return ts ? new Date(ts * 1000).toLocaleString() : never;
}

export function ProvidersPage() {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const signedIn = useSession((s) => s.phase === "signed_in");
  const q = useQuery({ queryKey: ["providers"], queryFn: () => api("/connections/overview", Overview), enabled: signedIn, refetchInterval: 30_000 });
  const checkAll = useMutation({
    mutationFn: () => api("/connections/check", Overview, { method: "POST" }),
    onSuccess: (d) => qc.setQueryData(["providers"], d),
  });
  const checkOne = useMutation({
    mutationFn: (id: string) => api(`/connections/${id}/check`, ProviderSchema, { method: "POST" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["providers"] }),
  });
  const rows = q.data?.connections ?? [];
  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-6" data-testid="providers-page">
      <header className="flex flex-wrap items-center gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{t("providers.title")}</h1>
          <p className="mt-1 text-sm text-nx-muted">{t("providers.subtitle")}</p>
        </div>
        <Button className="ms-auto" onClick={() => checkAll.mutate()} disabled={checkAll.isPending} data-testid="check-all">
          <RefreshCw className="size-4" aria-hidden="true" />
          {checkAll.isPending ? t("providers.checking") : t("providers.checkAll")}
        </Button>
      </header>
      {rows.length === 0 ? <p className="text-sm text-nx-muted">{t("providers.empty")}</p> : null}
      {GROUPS.map((g) => {
        const list = rows.filter((r) => r.group === g);
        if (list.length === 0) return null;
        return (
          <section key={g} aria-label={t(`providers.group.${g}`)} className="flex flex-col gap-3">
            <h2 className="text-lg font-semibold">{t(`providers.group.${g}`)}</h2>
            {list.map((r) => (
              <Card key={r.id} data-testid={`provider-${r.name}`}>
                <CardBody className="flex flex-col gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="font-semibold" dir="auto">{r.name}</h3>
                    <Badge tone={STATE_TONE[r.state] ?? "neutral"}>{t(`providers.state.${r.state}`, { defaultValue: r.state })}</Badge>
                    {!r.enabled ? <Badge>{t("providers.disabled")}</Badge> : null}
                    <span className="text-xs text-nx-muted" dir="ltr">{r.provider}{r.model ? ` · ${r.model}` : ""}</span>
                    <Button size="sm" variant="ghost" className="ms-auto" onClick={() => checkOne.mutate(r.id)} disabled={checkOne.isPending}>
                      {t("providers.check")}
                    </Button>
                  </div>
                  <dl className="grid gap-x-6 gap-y-1 text-sm md:grid-cols-2">
                    <div><dt className="inline text-nx-muted">{t("providers.lastOk")}: </dt><dd className="inline">{when(r.last_ok_at, t("providers.never"))}</dd></div>
                    <div><dt className="inline text-nx-muted">{t("providers.checkedAgo")}: </dt><dd className="inline" dir="ltr">{ageLabel(r.last_check_age_s, t("providers.never"))}{r.stale && r.last_check_age_s !== null ? <> · <Badge tone="warning">{t("providers.stale")}</Badge></> : null}</dd></div>
                    <div><dt className="inline text-nx-muted">{t("providers.latency")}: </dt><dd className="inline" dir="ltr">{r.latency_ms === null ? t("providers.unknown") : `${r.latency_ms} ms`}</dd></div>
                    <div><dt className="inline text-nx-muted">{t("providers.worked")}: </dt><dd className="inline">{r.worked.successes > 0 ? t("providers.workedTimes", { count: r.worked.successes, when: when(r.worked.last_success_at, "") }) : r.is_mock ? t("providers.simulatedOnly", { count: r.simulated.successes }) : t("providers.neverWorked")}</dd></div>
                    <div><dt className="inline text-nx-muted">{t("providers.agents")}: </dt><dd className="inline" dir="auto">{r.agents.map((a) => a.name).join("، ") || t("providers.none")}</dd></div>
                    <div className="md:col-span-2"><dt className="inline text-nx-muted">{t("providers.alternatives")}: </dt><dd className="inline" dir="auto">{r.alternatives.map((a) => `${a.name} (${t(`providers.state.${a.state}`, { defaultValue: a.state })})`).join("، ") || t("providers.none")}</dd></div>
                  </dl>
                  <p className="text-xs text-nx-muted">{t("providers.honest")}</p>
                </CardBody>
              </Card>
            ))}
          </section>
        );
      })}
    </div>
  );
}
