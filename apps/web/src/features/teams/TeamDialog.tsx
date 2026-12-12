import { Check, Plus, Sparkles, Trash2, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { ApiError } from "../backend/api/client";
import { useAgents, useSaveAgent } from "../backend/api/queries";
import { type TeamInput, useSaveTeam } from "../backend/api/teamQueries";
import { PATTERNS, type Team } from "../backend/api/teamSchemas";
import { ConnectionPicker } from "../platform/ConnectionPicker";
import { ModeToggle } from "../ui-mode/ModeToggle";
import { useUiMode } from "../ui-mode/uiMode";
import { autoAssign, readiness } from "./readiness";

const LIMITS = ["max_workers", "max_concurrency", "max_retries", "max_replans", "timeout_s", "worker_steps"] as const;
const DEFAULT_LIMITS: Record<string, number> = {
  max_workers: 64,
  max_concurrency: 64,
  max_retries: 2,
  max_replans: 1,
  timeout_s: 1800,
  worker_steps: 0,
  require_real_model: 0,
};
const ROLES = ["manager", "coder", "reviewer"];

interface Row {
  agent_id: string;
  role: string;
  capabilities: string;
}

function ReadyItem({ ok, label }: { ok: boolean; label: string }) {
  return (
    <li className={`flex items-center gap-1 text-xs ${ok ? "text-nx-success" : "text-nx-warning"}`}>
      {ok ? <Check className="size-3.5" aria-hidden="true" /> : <X className="size-3.5" aria-hidden="true" />}
      {label}
    </li>
  );
}

export function TeamDialog({ team, onClose }: { team?: Team; onClose(): void }) {
  const { t } = useTranslation();
  const agents = useAgents();
  const save = useSaveTeam(team?.id);
  const [name, setName] = useState(team?.name ?? "");
  const [description, setDescription] = useState(team?.description ?? "");
  const [pattern, setPattern] = useState<string>(team?.pattern ?? "hierarchical");
  const [limits, setLimits] = useState<Record<string, number>>({
    ...DEFAULT_LIMITS,
    ...(team?.limits ?? {}),
  });
  const [rows, setRows] = useState<Row[]>(
    team?.members.map((m) => ({
      agent_id: m.agent_id,
      role: m.role,
      capabilities: m.capabilities.join(", "),
    })) ?? [],
  );
  const advanced = useUiMode((m) => m.mode) === "advanced";
  const managerAgent = agents.data?.find((a) => a.id === rows.find((r) => r.role === "manager")?.agent_id);
  const saveManager = useSaveAgent(managerAgent?.id);
  const ready = readiness(rows);
  const used = new Set(rows.map((r) => r.agent_id));
  const free = (agents.data ?? []).filter((a) => !used.has(a.id));
  const patch = (i: number, p: Partial<Row>): void => setRows((rs) => rs.map((r, k) => (k === i ? { ...r, ...p } : r)));

  const submit = (): void => {
    const body: TeamInput = {
      name,
      description,
      pattern,
      limits,
      members: rows.map((r) => ({
        agent_id: r.agent_id,
        role: r.role.trim().toLowerCase(),
        capabilities: r.capabilities
          .split(",")
          .map((c) => c.trim())
          .filter(Boolean),
      })),
    };
    save.mutate(body, {
      onSuccess: () => {
        toast("success", t("teams.saved"));
        onClose();
      },
      onError: (e) => toast("danger", e instanceof ApiError ? t(`teams.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic")),
    });
  };

  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())} title={team ? t("teams.editTitle") : t("teams.new")} description={t("teams.dialogHelp")} size="lg">
      <form
        className="flex flex-col gap-5 p-5"
        data-testid="team-form"
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
      >
        <ModeToggle />
        <div className="grid gap-4 md:grid-cols-2">
          <Field label={t("teams.name")}>{(id) => <Input id={id} required maxLength={120} value={name} onChange={(e) => setName(e.target.value)} data-testid="team-name" />}</Field>
          <Field label={t("teams.patternLabel")} hint={t(`teams.patternHelp.${pattern}`)}>
            {(id, hint) => (
              <Select id={id} aria-describedby={hint} value={pattern} onChange={(e) => setPattern(e.target.value)} data-testid="team-pattern">
                {PATTERNS.map((p) => (
                  <option key={p} value={p}>
                    {t(`teams.pattern.${p}`)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <div className="md:col-span-2">
            <Field label={t("teams.description")}>{(id) => <Textarea id={id} rows={2} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} dir="auto" />}</Field>
          </div>
        </div>

        <fieldset className="flex flex-col gap-3">
          <legend className="mb-1 text-sm font-medium">{t("teams.members")}</legend>
          {rows.map((r, i) => (
            <div key={r.agent_id} className="grid items-end gap-2 rounded-nx-md border border-nx-border p-3 md:grid-cols-[1.2fr_1fr_1.4fr_auto]" data-testid="member-row">
              <Field label={t("teams.agent")}>
                {(id) => (
                  <Select id={id} value={r.agent_id} onChange={(e) => patch(i, { agent_id: e.target.value })}>
                    {(agents.data ?? [])
                      .filter((a) => a.id === r.agent_id || !used.has(a.id))
                      .map((a) => (
                        <option key={a.id} value={a.id}>
                          {a.name}
                        </option>
                      ))}
                  </Select>
                )}
              </Field>
              <Field label={t("teams.role")} hint={advanced ? undefined : t(`teams.roleHelp.${ROLES.includes(r.role) ? r.role : "other"}`)}>
                {(id, hint) =>
                  advanced ? (
                    <Input id={id} list="team-roles" value={r.role} onChange={(e) => patch(i, { role: e.target.value })} data-testid={`member-role-${i}`} />
                  ) : (
                    <Select id={id} aria-describedby={hint} value={r.role} onChange={(e) => patch(i, { role: e.target.value })} data-testid={`member-role-${i}`}>
                      {ROLES.map((role) => (
                        <option key={role} value={role}>
                          {t(`teams.roleName.${role}`)}
                        </option>
                      ))}
                      {ROLES.includes(r.role) ? null : <option value={r.role}>{r.role}</option>}
                    </Select>
                  )
                }
              </Field>
              {advanced ? <Field label={t("teams.capabilities")}>{(id) => <Input id={id} dir="ltr" placeholder="python, backend" value={r.capabilities} onChange={(e) => patch(i, { capabilities: e.target.value })} />}</Field> : <span aria-hidden="true" />}
              <Button variant="ghost" size="sm" aria-label={t("teams.removeMember")} onClick={() => setRows((rs) => rs.filter((_x, k) => k !== i))}>
                <Trash2 className="size-4" aria-hidden="true" />
              </Button>
            </div>
          ))}
          <datalist id="team-roles">
            {ROLES.map((r) => (
              <option key={r} value={r} />
            ))}
          </datalist>
          <div className="flex flex-wrap gap-2">
            <Button
              size="sm"
              disabled={free.length === 0 || ready.ok}
              onClick={() =>
                setRows((rs) =>
                  autoAssign(
                    rs,
                    free.map((a) => a.id),
                  ),
                )
              }
              data-testid="auto-fill"
            >
              <Sparkles className="size-4" aria-hidden="true" />
              {t("teams.autoFill")}
            </Button>
            <Button
              size="sm"
              disabled={free.length === 0}
              onClick={() =>
                setRows((rs) => [
                  ...rs,
                  {
                    agent_id: free[0]?.id ?? "",
                    role: rs.length === 0 ? "manager" : rs.some((r) => r.role === "coder") ? "reviewer" : "coder",
                    capabilities: "",
                  },
                ])
              }
              data-testid="add-member"
            >
              <Plus className="size-4" aria-hidden="true" />
              {t("teams.addMember")}
            </Button>
          </div>
          <ul className="flex flex-wrap gap-x-4 gap-y-1" aria-label={t("teams.readiness")}>
            <ReadyItem ok={ready.manager} label={t("teams.needManager")} />
            <ReadyItem ok={ready.worker} label={t("teams.needWorker")} />
            <ReadyItem ok={ready.reviewer} label={t("teams.needReviewer")} />
          </ul>
        </fieldset>

        {managerAgent ? (
          <fieldset className="flex flex-col gap-2" data-testid="manager-connection">
            <legend className="mb-1 text-sm font-medium">{t("teams.managerConnection", { name: managerAgent.name })}</legend>
            <p className="text-xs text-nx-muted">{t("teams.managerConnectionHelp")}</p>
            <ConnectionPicker
              value={managerAgent.spec.connection_id}
              onChange={(id) =>
                saveManager.mutate(
                  { spec: { ...managerAgent.spec, connection_id: id }, note: t("teams.managerConnectionNote") },
                  { onSuccess: () => toast("success", t("teams.managerConnectionSaved")), onError: (e) => toast("danger", e instanceof ApiError ? e.message : t("errors.generic")) },
                )
              }
            />
          </fieldset>
        ) : null}

        {advanced ? (
          <fieldset className="grid gap-3 md:grid-cols-3">
            <legend className="mb-1 text-sm font-medium">{t("teams.limits")}</legend>
            {LIMITS.map((k) => (
              <Field key={k} label={t(`teams.limit.${k}`)}>
                {(id) => (
                  <Input
                    id={id}
                    type="number"
                    min={k === "max_retries" || k === "max_replans" || k === "worker_steps" ? 0 : 1}
                    max={k === "worker_steps" ? 30 : undefined}
                    value={limits[k] ?? 0}
                    onChange={(e) =>
                      setLimits((l) => ({
                        ...l,
                        [k]: Number(e.target.value) || 0,
                      }))
                    }
                  />
                )}
              </Field>
            ))}
            <p className="text-xs text-nx-muted md:col-span-3">{t("teams.limit.worker_steps_help")}</p>
            <label className="flex items-start gap-2 text-sm md:col-span-3">
              <input
                type="checkbox"
                className="mt-1"
                checked={(limits.require_real_model ?? 0) === 1}
                onChange={(e) => setLimits((l) => ({ ...l, require_real_model: e.target.checked ? 1 : 0 }))}
                data-testid="require-real-model"
              />
              <span>
                {t("teams.limit.require_real_model")}
                <span className="block text-xs text-nx-muted">{t("teams.limit.require_real_model_help")}</span>
              </span>
            </label>
          </fieldset>
        ) : null}

        <div className="flex gap-2">
          <Button type="submit" variant="primary" disabled={save.isPending || !name.trim() || rows.length === 0} data-testid="team-save">
            {t("common.save")}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
