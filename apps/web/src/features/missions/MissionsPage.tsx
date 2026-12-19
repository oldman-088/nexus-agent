import { Plus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Input, Select, Textarea } from "@/components/ui/Field";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { formatRelative } from "@/lib/format";
import { ApiError } from "../backend/api/client";
import { useCapacity, useCreateMission, useMissions, useTeams } from "../backend/api/teamQueries";
import { useSession } from "../backend/store/session";
import { readiness } from "../teams/readiness";
import { MISSION_TONE } from "./statusTone";

function NewMissionDialog({ onClose }: { onClose(): void }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const teams = useTeams();
  const create = useCreateMission();
  const capacity = useCapacity();
  const ready = (teams.data ?? []).filter((x) => readiness(x.members).ok);
  const [teamId, setTeamId] = useState("");
  const [title, setTitle] = useState("");
  const [objective, setObjective] = useState("");
  const [auto, setAuto] = useState(false);
  const [checks, setChecks] = useState("");
  const [importPath, setImportPath] = useState("");
  const [mode, setMode] = useState<"parallel" | "sequential">("parallel");
  const [workers, setWorkers] = useState("");
  const [together, setTogether] = useState("");
  const safe = capacity.data?.safe ?? 1;
  const top = capacity.data?.max_workers ?? 50;
  const num = (v: string) => Math.min(top, Math.max(1, Math.floor(Number(v) || 0)));
  const chosen = teamId || ready[0]?.id || "";
  return (
    <Dialog open onOpenChange={(o) => (o ? undefined : onClose())} title={t("missions.new")} description={t("missions.newHelp")} size="lg">
      <form
        className="flex flex-col gap-4 p-5"
        data-testid="mission-form"
        onSubmit={(e) => {
          e.preventDefault();
          const required_checks = checks.split("\n").map((c) => c.trim()).filter(Boolean); // one command per line
          create.mutate(
            { team_id: chosen, title, objective, auto_approve_plan: auto, ...(required_checks.length ? { required_checks } : {}), ...(importPath.trim() ? { import_path: importPath.trim() } : {}), ...(mode === "sequential" ? { mode } : {}), ...(workers || together ? { limits: { ...(workers ? { max_workers: num(workers) } : {}), ...(together ? { max_concurrency: num(together) } : {}) } } : {}) },
            {
              onSuccess: (m) => void navigate(`/missions/${m.id}`),
              onError: (err) =>
                toast("danger", err instanceof ApiError ? t(`missions.errors.${err.code}`, { defaultValue: err.message, reason: err.message }) : t("errors.generic")),
            },
          );
        }}
      >
        {ready.length === 0 ? <p className="text-sm text-nx-warning">{t("missions.noReadyTeam")}</p> : null}
        <Field label={t("missions.team")}>
          {(id) => (
            <Select id={id} value={chosen} onChange={(e) => setTeamId(e.target.value)} data-testid="mission-team">
              {ready.map((x) => (
                <option key={x.id} value={x.id}>
                  {x.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label={t("missions.titleLabel")}>{(id) => <Input id={id} required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} data-testid="mission-title" />}</Field>
        <Field label={t("missions.objective")} hint={t("missions.objectiveHint")}>
          {(id, hint) => <Textarea id={id} required rows={4} maxLength={8000} dir="auto" aria-describedby={hint} value={objective} onChange={(e) => setObjective(e.target.value)} data-testid="mission-objective" />}
        </Field>
        <Field label={t("missions.importPath")} hint={t("missions.importPathHint")}>
          {(id, hint) => <Input id={id} dir="ltr" aria-describedby={hint} className="font-mono text-xs" placeholder="/home/me/my-project" value={importPath} onChange={(e) => setImportPath(e.target.value)} data-testid="mission-import" />}
        </Field>
        <Field label={t("missions.mode")} hint={t(`missions.modeHelp.${mode}`)}>
          {(id, hint) => (
            <Select id={id} aria-describedby={hint} value={mode} onChange={(e) => setMode(e.target.value as "parallel" | "sequential")} data-testid="mission-mode">
              <option value="parallel">{t("missions.modes.parallel")}</option>
              <option value="sequential">{t("missions.modes.sequential")}</option>
            </Select>
          )}
        </Field>
        {mode === "parallel" ? (
          <div className="grid grid-cols-2 gap-3">
            <Field label={t("missions.workers")} hint={t("missions.workersHint", { max: top })}>
              {(id, hint) => <Input id={id} type="number" min={1} max={top} aria-describedby={hint} value={workers} onChange={(e) => setWorkers(e.target.value)} data-testid="mission-workers" />}
            </Field>
            <Field label={t("missions.together")} hint={t("missions.togetherHint", { safe, mb: capacity.data?.profile_mb ?? 0 })}>
              {(id, hint) => <Input id={id} type="number" min={1} max={top} aria-describedby={hint} value={together} placeholder={String(safe)} onChange={(e) => setTogether(e.target.value)} data-testid="mission-together" />}
            </Field>
            {together && num(together) > safe ? <p role="alert" className="col-span-2 text-xs text-nx-warning" data-testid="together-warning">{t("missions.warning.concurrency_above_safe", { safe })}</p> : null}
          </div>
        ) : null}
        <Field label={t("missions.requiredChecks")} hint={t("missions.requiredChecksHint")}>
          {(id, hint) => <Textarea id={id} dir="ltr" rows={2} aria-describedby={hint} className="font-mono text-xs" value={checks} onChange={(e) => setChecks(e.target.value)} data-testid="mission-checks" />}
        </Field>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" className="mt-1" checked={auto} onChange={(e) => setAuto(e.target.checked)} data-testid="mission-auto" />
          <span>
            {t("missions.autoApprove")}
            <span className="block text-xs text-nx-muted">{t("missions.autoApproveHelp")}</span>
          </span>
        </label>
        <div className="flex gap-2">
          <Button type="submit" variant="primary" disabled={create.isPending || !chosen || !title.trim() || !objective.trim()} data-testid="mission-create">
            {t("missions.start")}
          </Button>
          <Button variant="ghost" onClick={onClose}>
            {t("common.cancel")}
          </Button>
        </div>
      </form>
    </Dialog>
  );
}

export function MissionsPage() {
  const { t } = useTranslation();
  const missions = useMissions();
  const canWrite = useSession((s) => s.can("missions:write"));
  const [open, setOpen] = useState(false);
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{t("missions.title")}</h1>
          <p className="mt-1 text-sm text-nx-muted">{t("missions.subtitle")}</p>
        </div>
        {canWrite ? (
          <Button variant="primary" onClick={() => setOpen(true)} data-testid="new-mission">
            <Plus className="size-4" aria-hidden="true" />
            {t("missions.new")}
          </Button>
        ) : null}
      </header>
      {missions.isPending ? (
        <LoadingRows />
      ) : missions.isError ? (
        <ErrorState message={t("errors.generic")} onRetry={() => void missions.refetch()} />
      ) : missions.data.length === 0 ? (
        <EmptyState title={t("missions.emptyTitle")} description={t("missions.emptyHelp")} />
      ) : (
        <ul className="flex flex-col gap-2" data-testid="mission-list">
          {missions.data.map((m) => (
            <li key={m.id}>
              <Link to={`/missions/${m.id}`} className="flex flex-wrap items-center gap-3 rounded-nx-lg border border-nx-border bg-nx-surface px-4 py-3 hover:bg-nx-surface-2">
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium" dir="auto">{m.title}</span>
                  <span className="block truncate text-xs text-nx-muted" dir="auto">{m.objective}</span>
                </span>
                <Badge tone={MISSION_TONE[m.status]}>{t(`missions.status.${m.status}`)}</Badge>
                <span className="text-xs text-nx-muted">{formatRelative(m.created_at)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {open ? <NewMissionDialog onClose={() => setOpen(false)} /> : null}
    </div>
  );
}
