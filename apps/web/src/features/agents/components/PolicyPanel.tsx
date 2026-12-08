import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody } from "@/components/ui/Card";
import { Input, Select } from "@/components/ui/Field";
import { ErrorState, LoadingRows } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { ApiError, api } from "@/features/backend/api/client";
import { useSaveAgent } from "@/features/backend/api/queries";
import type { Agent } from "@/features/backend/api/schemas";
import { useSession } from "@/features/backend/store/session";

const TeamPolicy = z.object({
  team_id: z.string(),
  team_name: z.string(),
  role: z.string(),
  role_maximum: z.array(z.string()),
  effective: z.array(z.string()),
  narrowed_away: z.array(z.string()),
  retry: z.object({
    team_max_retries: z.number(),
    max_retries: z.number(),
    retry_on: z.array(z.string()),
    backoff_s: z.number(),
    backoff_max_s: z.number(),
    use_fallback: z.boolean(),
  }),
});
export const PolicySchema = z.object({
  agent_id: z.string(),
  requested: z.object({ permissions: z.record(z.string(), z.unknown()), retry_policy: z.record(z.string(), z.unknown()) }),
  all_actions: z.array(z.string()),
  risks: z.array(z.string()),
  retry_classes: z.array(z.string()),
  tools: z.array(z.object({ name: z.string(), risk: z.string(), allowed: z.boolean(), denied_because: z.string().nullable() })),
  teams: z.array(TeamPolicy),
  note: z.string(),
});
export type Policy = z.infer<typeof PolicySchema>;

export interface PolicyEdits {
  deny: string[];
  maxToolRisk: string; // "" = no cap
  denyTools: string;
  maxRetries: string; // "" = no limit of its own
  retryOn: string[];
  backoffS: string;
  useFallback: boolean;
}

export function editsOf(p: Policy): PolicyEdits {
  const perms = p.requested.permissions;
  const retry = p.requested.retry_policy;
  const list = (v: unknown): string[] => (Array.isArray(v) ? v.map(String) : []);
  return {
    deny: list(perms.deny),
    maxToolRisk: typeof perms.max_tool_risk === "string" ? perms.max_tool_risk : "",
    denyTools: list(perms.deny_tools).join(", "),
    maxRetries: typeof retry.max_retries === "number" ? String(retry.max_retries) : "",
    retryOn: "retry_on" in retry ? list(retry.retry_on) : [...p.retry_classes],
    backoffS: typeof retry.backoff_s === "number" ? String(retry.backoff_s) : "",
    useFallback: retry.use_fallback !== false,
  };
}

/** The two settings objects the backend stores. Only narrowing is offered: there is no 'allow' to widen a role. */
export function settingsOf(e: PolicyEdits, classes: string[]): { permissions: Record<string, unknown>; retry_policy: Record<string, unknown> } {
  const permissions: Record<string, unknown> = {};
  if (e.deny.length) permissions.deny = e.deny;
  if (e.maxToolRisk) permissions.max_tool_risk = e.maxToolRisk;
  const tools = e.denyTools.split(",").map((x) => x.trim()).filter(Boolean);
  if (tools.length) permissions.deny_tools = tools;
  const retry_policy: Record<string, unknown> = {};
  if (e.maxRetries.trim() !== "" && Number.isFinite(Number(e.maxRetries))) retry_policy.max_retries = Math.max(0, Math.floor(Number(e.maxRetries)));
  if (e.retryOn.length !== classes.length || e.retryOn.some((c) => !classes.includes(c))) retry_policy.retry_on = e.retryOn;
  if (e.backoffS.trim() !== "" && Number.isFinite(Number(e.backoffS))) retry_policy.backoff_s = Math.max(0, Number(e.backoffS));
  if (!e.useFallback) retry_policy.use_fallback = false;
  return { permissions, retry_policy };
}

function toggled(list: string[], item: string, on: boolean): string[] {
  return on ? [...new Set([...list, item])] : list.filter((x) => x !== item);
}

export function PolicyPanel({ agent }: { agent: Agent }) {
  const { t } = useTranslation();
  const canWrite = useSession((s) => s.can("agents:write"));
  const q = useQuery({ queryKey: ["agent-policy", agent.id, agent.current_version], queryFn: () => api(`/agents/${agent.id}/policy`, PolicySchema) });
  const save = useSaveAgent(agent.id);
  const [edits, setEdits] = useState<PolicyEdits | null>(null);
  if (q.isPending) return <LoadingRows />;
  if (q.isError) return <ErrorState message={t("policy.loadFailed")} onRetry={() => void q.refetch()} />;
  const p = q.data;
  const e = edits ?? editsOf(p);
  const set = (patch: Partial<PolicyEdits>): void => setEdits({ ...e, ...patch });
  const submit = (): void =>
    save.mutate(
      { spec: { ...agent.spec, ...settingsOf(e, p.retry_classes) }, note: t("policy.versionNote") },
      {
        onSuccess: () => { setEdits(null); toast("success", t("policy.saved")); },
        onError: (err) => toast("danger", err instanceof ApiError ? err.message : t("errors.generic")),
      },
    );
  return (
    <Card data-testid="policy-panel">
      <CardBody className="flex flex-col gap-5">
        <header>
          <h2 className="text-lg font-semibold">{t("policy.title")}</h2>
          <p className="text-sm text-nx-muted">{t("policy.intro")}</p>
        </header>

        <section className="flex flex-col gap-2">
          <h3 className="font-medium">{t("policy.effectiveTitle")}</h3>
          {p.teams.length === 0 ? <p className="text-sm text-nx-muted">{t("policy.noTeams")}</p> : null}
          {p.teams.map((tm) => (
            <div key={tm.team_id} className="rounded-nx-md border border-nx-border p-3 text-sm" data-testid="policy-team">
              <div className="flex flex-wrap items-center gap-2">
                <strong dir="auto">{tm.team_name}</strong><Badge>{tm.role}</Badge>
              </div>
              <p className="mt-1"><span className="text-nx-muted">{t("policy.mayDo")}: </span><span dir="ltr">{tm.effective.join(", ") || "—"}</span></p>
              {tm.narrowed_away.length ? <p><span className="text-nx-muted">{t("policy.narrowedAway")}: </span><span dir="ltr">{tm.narrowed_away.join(", ")}</span></p> : null}
              <p><span className="text-nx-muted">{t("policy.roleMax")}: </span><span dir="ltr">{tm.role_maximum.join(", ")}</span></p>
              <p>
                <span className="text-nx-muted">{t("policy.effectiveRetries")}: </span>
                {t("policy.retriesLine", { n: tm.retry.max_retries, team: tm.retry.team_max_retries })}
              </p>
            </div>
          ))}
          <p className="text-xs text-nx-muted">{p.teams.length ? t("policy.missionLimit") : ""}</p>
        </section>

        <section className="flex flex-col gap-2">
          <h3 className="font-medium">{t("policy.toolsTitle")}</h3>
          {p.tools.length === 0 ? <p className="text-sm text-nx-muted">{t("policy.noTools")}</p> : (
            <ul className="flex flex-col gap-1 text-sm">
              {p.tools.map((tool) => (
                <li key={tool.name} className="flex flex-wrap items-center gap-2" data-testid="policy-tool">
                  <span dir="ltr">{tool.name}</span><Badge>{t(`policy.risk.${tool.risk}`, { defaultValue: tool.risk })}</Badge>
                  {tool.allowed ? <Badge tone="success">{t("policy.allowed")}</Badge> : <><Badge tone="danger">{t("policy.denied")}</Badge><span className="text-nx-muted" dir="auto">{tool.denied_because}</span></>}
                </li>
              ))}
            </ul>
          )}
        </section>

        {canWrite ? (
          <section className="flex flex-col gap-4" data-testid="policy-editor">
            <h3 className="font-medium">{t("policy.editTitle")}</h3>
            <p className="text-xs text-nx-muted">{t("policy.onlyNarrow")}</p>
            <fieldset className="flex flex-col gap-1">
              <legend className="mb-1 text-sm font-medium">{t("policy.denyActions")}</legend>
              {p.all_actions.map((a) => (
                <label key={a} className="flex items-center gap-2 text-sm" dir="ltr">
                  <input type="checkbox" checked={e.deny.includes(a)} onChange={(ev) => set({ deny: toggled(e.deny, a, ev.target.checked) })} />{a}
                </label>
              ))}
            </fieldset>
            <label className="flex flex-col gap-1 text-sm">{t("policy.maxToolRisk")}
              <Select value={e.maxToolRisk} onChange={(ev) => set({ maxToolRisk: ev.target.value })}>
                <option value="">{t("policy.noCap")}</option>
                {p.risks.map((r) => <option key={r} value={r}>{t(`policy.risk.${r}`, { defaultValue: r })}</option>)}
              </Select>
            </label>
            <label className="flex flex-col gap-1 text-sm">{t("policy.denyTools")}
              <Input value={e.denyTools} onChange={(ev) => set({ denyTools: ev.target.value })} dir="ltr" />
            </label>
            <h3 className="font-medium">{t("policy.retryTitle")}</h3>
            <label className="flex flex-col gap-1 text-sm">{t("policy.maxRetries")}
              <Input type="number" min={0} value={e.maxRetries} onChange={(ev) => set({ maxRetries: ev.target.value })} dir="ltr" />
            </label>
            <fieldset className="flex flex-col gap-1">
              <legend className="mb-1 text-sm font-medium">{t("policy.retryOn")}</legend>
              {p.retry_classes.map((c) => (
                <label key={c} className="flex items-center gap-2 text-sm">
                  <input type="checkbox" checked={e.retryOn.includes(c)} onChange={(ev) => set({ retryOn: toggled(e.retryOn, c, ev.target.checked) })} />{t(`policy.class.${c}`, { defaultValue: c })}
                </label>
              ))}
            </fieldset>
            <label className="flex flex-col gap-1 text-sm">{t("policy.backoff")}
              <Input type="number" min={0} value={e.backoffS} onChange={(ev) => set({ backoffS: ev.target.value })} dir="ltr" />
            </label>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={e.useFallback} onChange={(ev) => set({ useFallback: ev.target.checked })} />{t("policy.useFallback")}
            </label>
            <div className="flex gap-2">
              <Button variant="primary" onClick={submit} disabled={save.isPending || edits === null} data-testid="policy-save">{t("policy.save")}</Button>
              {edits !== null ? <Button onClick={() => setEdits(null)}>{t("common.cancel")}</Button> : null}
            </div>
          </section>
        ) : null}
      </CardBody>
    </Card>
  );
}
