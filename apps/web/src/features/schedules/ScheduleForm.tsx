import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Field, Input, Select, Textarea } from "@/components/ui/Field";
import { usePlatformAction } from "../backend/api/platformQueries";
import { useAgents } from "../backend/api/queries";
import { useWorkflows } from "../workflows/api";

const epoch = (local: string): number | null => (local ? new Date(local).getTime() / 1000 : null);

export function ScheduleForm() {
  const { t } = useTranslation();
  const act = usePlatformAction();
  const agents = useAgents().data ?? [];
  const workflows = (useWorkflows().data ?? []).filter((w) => w.latest_version > 0);
  const [f, setF] = useState({ name: "", kind: "cron", cron: "0 9 * * *", minutes: "60", timezone: Intl.DateTimeFormat().resolvedOptions().timeZone, start: "", end: "", maxRuns: "", retries: "0", retryDelay: "60", notify: true, targetType: "workflow", target: "", input: "" });
  const set = (patch: Partial<typeof f>): void => setF((x) => ({ ...x, ...patch }));
  const targets = f.targetType === "agent" ? agents.map((a) => [a.id, a.name]) : workflows.map((w) => [w.id, w.name]);
  const submit = (): void =>
    act.mutate({
      path: "/schedules",
      body: {
        name: f.name, kind: f.kind, cron: f.kind === "cron" ? f.cron : "", interval_s: f.kind === "interval" ? Number(f.minutes) * 60 : 0, timezone: f.timezone,
        start_at: epoch(f.start), end_at: epoch(f.end), max_runs: f.maxRuns ? Number(f.maxRuns) : null, retry_max: Number(f.retries), retry_delay_s: Number(f.retryDelay),
        notify_on_failure: f.notify, target_type: f.targetType, target_id: f.target, input: f.input,
      },
    }, { onSuccess: () => set({ name: "" }) });
  return (
    <form className="grid gap-3 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); submit(); }} data-testid="schedule-form">
      <Field label={t("schedules.name")}>{(id) => <Input id={id} required maxLength={120} value={f.name} onChange={(e) => set({ name: e.target.value })} data-testid="schedule-name" />}</Field>
      <Field label={t("schedules.targetType")}>{(id) => <Select id={id} value={f.targetType} onChange={(e) => set({ targetType: e.target.value, target: "" })}><option value="workflow">{t("schedules.workflow")}</option><option value="agent">{t("schedules.agent")}</option></Select>}</Field>
      <Field label={t("schedules.target")}>{(id) => <Select id={id} required value={f.target} onChange={(e) => set({ target: e.target.value })} data-testid="schedule-target"><option value="">{t("studio.choose")}</option>{targets.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>}</Field>
      <div className="md:col-span-3"><Field label={t("schedules.input")}>{(id) => <Textarea id={id} rows={2} dir="auto" required={f.targetType === "agent"} value={f.input} onChange={(e) => set({ input: e.target.value })} data-testid="schedule-input" />}</Field></div>
      <Field label={t("schedules.kind")}>{(id) => <Select id={id} value={f.kind} onChange={(e) => set({ kind: e.target.value })} data-testid="schedule-kind">{["once", "interval", "cron"].map((k) => <option key={k} value={k}>{t(`schedules.kinds.${k}`)}</option>)}</Select>}</Field>
      {f.kind === "cron" ? <Field label={t("schedules.cron")} hint={t("schedules.cronHint")}>{(id) => <Input id={id} dir="ltr" required value={f.cron} onChange={(e) => set({ cron: e.target.value })} data-testid="schedule-cron" />}</Field> : null}
      {f.kind === "interval" ? <Field label={t("schedules.minutes")}>{(id) => <Input id={id} type="number" min={1} required value={f.minutes} onChange={(e) => set({ minutes: e.target.value })} />}</Field> : null}
      <Field label={t("schedules.timezone")}>{(id) => <Input id={id} dir="ltr" required value={f.timezone} onChange={(e) => set({ timezone: e.target.value })} />}</Field>
      <Field label={t("schedules.start")}>{(id) => <Input id={id} type="datetime-local" required={f.kind === "once"} value={f.start} onChange={(e) => set({ start: e.target.value })} data-testid="schedule-start" />}</Field>
      <Field label={t("schedules.end")}>{(id) => <Input id={id} type="datetime-local" value={f.end} onChange={(e) => set({ end: e.target.value })} />}</Field>
      <Field label={t("schedules.maxRuns")}>{(id) => <Input id={id} type="number" min={1} value={f.maxRuns} onChange={(e) => set({ maxRuns: e.target.value })} />}</Field>
      <Field label={t("schedules.retries")}>{(id) => <Input id={id} type="number" min={0} max={10} value={f.retries} onChange={(e) => set({ retries: e.target.value })} />}</Field>
      <Field label={t("schedules.retryDelay")}>{(id) => <Input id={id} type="number" min={1} value={f.retryDelay} onChange={(e) => set({ retryDelay: e.target.value })} />}</Field>
      <label className="flex items-center gap-2 self-end text-sm"><input type="checkbox" checked={f.notify} onChange={(e) => set({ notify: e.target.checked })} />{t("schedules.notify")}</label>
      <Button type="submit" variant="primary" disabled={act.isPending} className="self-start" data-testid="schedule-create">{t("schedules.create")}</Button>
    </form>
  );
}
