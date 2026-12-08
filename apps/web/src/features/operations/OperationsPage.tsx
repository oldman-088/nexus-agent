import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody } from "@/components/ui/Card";
import { Dialog } from "@/components/ui/Dialog";
import { Select, Textarea } from "@/components/ui/Field";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { ApiError, api } from "@/features/backend/api/client";
import { useSession } from "@/features/backend/store/session";

export const OperationSchema = z.object({
  id: z.string(),
  key: z.string(),
  kind: z.string(),
  target: z.string(),
  agent_id: z.string().nullable(),
  run_id: z.string().nullable(),
  mission_id: z.string().nullable(),
  task_id: z.string().nullable(),
  status: z.string(),
  idempotency: z.string(),
  attempts: z.number(),
  settled: z.boolean(),
  error: z.unknown().nullable().optional(),
  history: z.array(z.record(z.string(), z.unknown())).default([]),
  resolved_by: z.string().nullable(),
  epoch: z.string().nullable().default(null),
  transport_keys: z.array(z.string()).default([]),
  result_recorded: z.boolean().default(false),
  created_at: z.number(),
  updated_at: z.number(),
});
export type Operation = z.infer<typeof OperationSchema>;
const List = z.object({ operations: z.array(OperationSchema) });

export const MIN_NOTE = 10;
export const MIN_REPLAY_NOTE = 25;

/** What the person is deciding. Success and failure are statements about the past; replay is permission for a repeat. */
export type Outcome = "succeeded" | "failed" | "replay";

export function statusOf(op: Pick<Operation, "status" | "resolved_by">): { tone: Tone; key: string } {
  if (op.status === "unknown") return { tone: "warning", key: "unknown" };
  if (op.status === "replay") return { tone: "danger", key: "replayAuthorized" };
  if (op.status === "succeeded") return { tone: "success", key: op.resolved_by ? "succeededByOwner" : "succeeded" };
  if (op.status === "failed") return { tone: "danger", key: op.resolved_by ? "failedByOwner" : "failed" };
  return { tone: "info", key: "started" };
}

/** The note the backend will require, so the button can say why it is disabled (the backend still decides). */
export function noteIsEnough(note: string, outcome: Outcome, risky: boolean): boolean {
  const n = note.trim().split(/\s+/).join(" ").length;
  if (outcome === "replay") return n >= MIN_REPLAY_NOTE;
  return !risky || n >= MIN_NOTE;
}

export function ResolveDialog({ op, onClose }: { op: Operation; onClose(): void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [outcome, setOutcome] = useState<Outcome>("succeeded");
  const [note, setNote] = useState("");
  const [result, setResult] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const risky = op.kind === "tool_call" || op.idempotency === "none";
  const send = useMutation({
    mutationFn: () =>
      api(`/external-operations/${op.id}/resolve`, OperationSchema, {
        method: "POST",
        body: { outcome, note, confirm_replay: outcome === "replay" && confirmed, ...(outcome === "succeeded" && result.trim() ? { result } : {}) },
      }),
    onSuccess: () => {
      toast("success", t("operations.resolved"));
      void qc.invalidateQueries({ queryKey: ["operations"] });
      onClose();
    },
    onError: (e) => toast("danger", e instanceof ApiError ? e.message : t("operations.failedToSave")),
  });
  const ready = noteIsEnough(note, outcome, risky) && (outcome !== "replay" || confirmed);
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()} title={t("operations.resolveTitle")} description={t("operations.resolveIntro")} size="lg">
      <div className="flex flex-col gap-4 p-5" data-testid="resolve-dialog">
        <p className="rounded-nx-md border border-nx-warning bg-nx-warning-bg p-3 text-sm">{t("operations.duplicateWarning")}</p>
        <fieldset className="flex flex-col gap-2">
          <legend className="mb-1 text-sm font-medium">{t("operations.whatHappened")}</legend>
          {(["succeeded", "failed", "replay"] as const).map((o) => (
            <label key={o} className="flex items-start gap-2 text-sm">
              <input type="radio" name="outcome" value={o} checked={outcome === o} onChange={() => { setOutcome(o); setConfirmed(false); }} className="mt-1" />
              <span>
                <strong>{t(`operations.outcome.${o}`)}</strong>
                <span className="block text-nx-muted">{t(`operations.outcomeHelp.${o}`)}</span>
              </span>
            </label>
          ))}
        </fieldset>
        {outcome === "succeeded" && op.kind === "model_call" ? (
          <label className="flex flex-col gap-1 text-sm">
            {t("operations.answerOptional")}
            <Textarea rows={4} value={result} onChange={(e) => setResult(e.target.value)} dir="auto" />
            <span className="text-xs text-nx-muted">{t("operations.noAnswerHint")}</span>
          </label>
        ) : null}
        <label className="flex flex-col gap-1 text-sm">
          {outcome === "replay" || risky ? t("operations.noteMin", { min: outcome === "replay" ? MIN_REPLAY_NOTE : MIN_NOTE }) : t("operations.noteOptional")}
          <Textarea rows={3} value={note} onChange={(e) => setNote(e.target.value)} maxLength={500} dir="auto" data-testid="resolve-note" />
        </label>
        {outcome === "replay" ? (
          <label className="flex items-start gap-2 rounded-nx-md border border-nx-danger p-3 text-sm">
            <input type="checkbox" checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} className="mt-1" data-testid="confirm-replay" />
            <span>{t("operations.confirmReplay")}</span>
          </label>
        ) : null}
        <div className="flex justify-end gap-2">
          <Button onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant={outcome === "replay" ? "danger" : "primary"} disabled={!ready || send.isPending} onClick={() => send.mutate()} data-testid="resolve-submit">
            {t(`operations.submit.${outcome}`)}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

function when(ts: number): string {
  return new Date(ts * 1000).toLocaleString();
}

function Row({ op, canResolve, onResolve }: { op: Operation; canResolve: boolean; onResolve(): void }) {
  const { t } = useTranslation();
  const s = statusOf(op);
  const [open, setOpen] = useState(false);
  return (
    <Card>
      <CardBody className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={s.tone}>{t(`operations.status.${s.key}`)}</Badge>
          <Badge>{t(`operations.kind.${op.kind}`, { defaultValue: op.kind })}</Badge>
          <span className="font-medium" dir="ltr">{op.target}</span>
          <span className="text-xs text-nx-muted">{t("operations.attempts", { count: op.attempts })}</span>
          <span className="ms-auto text-xs text-nx-muted">{when(op.updated_at)}</span>
          {op.status === "unknown" && canResolve ? (
            <Button size="sm" variant="primary" onClick={onResolve} data-testid="resolve-open">{t("operations.resolve")}</Button>
          ) : null}
          <Button size="sm" variant="ghost" onClick={() => setOpen(!open)} aria-expanded={open}>{open ? t("operations.hide") : t("operations.details")}</Button>
        </div>
        {op.status === "unknown" ? <p className="text-sm text-nx-warning">{t("operations.unknownExplained")}</p> : null}
        {op.status === "succeeded" && op.kind === "model_call" && !op.result_recorded ? <p className="text-sm text-nx-muted">{t("operations.noResultRecorded")}</p> : null}
        {open ? (
          <dl className="grid gap-x-6 gap-y-1 text-sm md:grid-cols-2" data-testid="op-details">
            <div><dt className="inline text-nx-muted">{t("operations.identity")}: </dt><dd className="inline break-all" dir="ltr">{op.key}</dd></div>
            <div><dt className="inline text-nx-muted">{t("operations.guarantee")}: </dt><dd className="inline">{t(`operations.mode.${op.idempotency}`, { defaultValue: op.idempotency })}</dd></div>
            <div><dt className="inline text-nx-muted">{t("operations.mission")}: </dt><dd className="inline" dir="ltr">{op.mission_id ?? op.run_id ?? "—"}</dd></div>
            <div><dt className="inline text-nx-muted">{t("operations.agent")}: </dt><dd className="inline" dir="ltr">{op.agent_id ?? "—"}</dd></div>
            <div className="md:col-span-2"><dt className="inline text-nx-muted">{t("operations.sentUnder")}: </dt><dd className="inline break-all" dir="ltr">{op.transport_keys.length ? op.transport_keys.join("  →  ") : "—"}</dd></div>
            {op.error ? <div className="md:col-span-2"><dt className="inline text-nx-muted">{t("operations.error")}: </dt><dd className="inline break-all" dir="ltr">{JSON.stringify(op.error)}</dd></div> : null}
            <div className="md:col-span-2">
              <dt className="text-nx-muted">{t("operations.historyTitle")}</dt>
              <dd>
                <ol className="mt-1 flex flex-col gap-1">
                  {op.history.map((h, i) => (
                    <li key={i} className="text-xs" dir="ltr">
                      {typeof h.at === "number" ? `${when(h.at)} · ` : ""}<strong>{String(h.status ?? "")}</strong>{h.note ? ` — ${String(h.note)}` : ""}
                    </li>
                  ))}
                </ol>
              </dd>
            </div>
          </dl>
        ) : null}
      </CardBody>
    </Card>
  );
}

const FILTERS = ["", "unknown", "started", "succeeded", "failed", "replay"] as const;

export function OperationsPage() {
  const { t } = useTranslation();
  const signedIn = useSession((s) => s.phase === "signed_in");
  const canResolve = useSession((s) => s.can("settings:write"));
  const [status, setStatus] = useState<string>("");
  const [picked, setPicked] = useState<Operation | null>(null);
  const q = useQuery({
    queryKey: ["operations", status],
    queryFn: () => api(`/external-operations?limit=200${status ? `&status=${status}` : ""}`, List),
    enabled: signedIn,
    refetchInterval: 15_000,
  });
  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6" data-testid="operations-page">
      <header className="flex flex-wrap items-center gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{t("operations.title")}</h1>
          <p className="mt-1 text-sm text-nx-muted">{t("operations.subtitle")}</p>
        </div>
        <Select className="ms-auto w-48" value={status} onChange={(e) => setStatus(e.target.value)} aria-label={t("operations.filter")}>
          {FILTERS.map((f) => (
            <option key={f} value={f}>{f ? t(`operations.filterOption.${f}`) : t("operations.filterOption.all")}</option>
          ))}
        </Select>
      </header>
      {q.isPending ? <LoadingRows /> : q.isError ? <ErrorState message={t("operations.loadFailed")} onRetry={() => void q.refetch()} /> : q.data.operations.length === 0 ? (
        <EmptyState title={t("operations.empty")} />
      ) : (
        <section className="flex flex-col gap-3">
          {q.data.operations.map((op) => <Row key={op.id} op={op} canResolve={canResolve} onResolve={() => setPicked(op)} />)}
        </section>
      )}
      {picked ? <ResolveDialog op={picked} onClose={() => setPicked(null)} /> : null}
    </div>
  );
}
