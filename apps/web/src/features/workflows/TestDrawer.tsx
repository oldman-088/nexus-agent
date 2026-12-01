import { Check, Play, X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Field, Select, Textarea } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { useApprovals, useDecide, useRunAction } from "../backend/api/queries";
import { useSession } from "../backend/store/session";
import { RUN_TONE } from "../runs/RunsPage";
import type { WorkflowRun } from "./api";

interface Props {
  run: WorkflowRun | undefined;
  versions: number[];
  starting: boolean;
  hint: string;
  onStart(input: string, version: number | null): void;
}

/** Run the saved draft (or a published version) on a sample input and watch it node by node. */
export function TestDrawer({ run, versions, starting, hint, onStart }: Props) {
  const { t } = useTranslation();
  const [input, setInput] = useState("");
  const [version, setVersion] = useState("");
  const approvals = (useApprovals("pending").data ?? []).filter((a) => a.run_id === run?.id);
  const decide = useDecide();
  const act = useRunAction();
  const can = useSession((s) => s.can);
  const fail = (e: Error): void => toast("danger", e.message);
  const active = run && ["queued", "running", "waiting_approval", "paused"].includes(run.status);
  return (
    <section aria-label={t("studio.test")} className="flex flex-col gap-3 rounded-nx-lg border border-nx-border bg-nx-surface p-3" data-testid="test-drawer">
      <div className="grid gap-3 md:grid-cols-[1fr_12rem_auto] md:items-end">
        <Field label={t("studio.testInput")} hint={hint || undefined}>
          {(id) => <Textarea id={id} rows={2} dir="auto" value={input} onChange={(e) => setInput(e.target.value)} data-testid="test-input" />}
        </Field>
        <Field label={t("studio.testTarget")}>
          {(id) => (
            <Select id={id} value={version} onChange={(e) => setVersion(e.target.value)} data-testid="test-version">
              <option value="">{t("studio.draft")}</option>
              {versions.map((v) => (
                <option key={v} value={v}>{t("studio.versionN", { n: v })}</option>
              ))}
            </Select>
          )}
        </Field>
        <Button variant="primary" disabled={starting || !can("workflows:write")} onClick={() => onStart(input, version ? Number(version) : null)} data-testid="test-run">
          <Play className="size-4 nx-flip-rtl" aria-hidden="true" />
          {t("studio.runTest")}
        </Button>
      </div>
      {run ? (
        <div className="flex flex-col gap-2" aria-live="polite">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={RUN_TONE[run.status]}><span data-testid="test-status" data-status={run.status}>{t(`runStatus.${run.status}`)}</span></Badge>
            <Link to={`/runs/${run.id}`} className="text-sm text-nx-accent underline" data-testid="open-timeline">{t("studio.openTimeline")}</Link>
            {run.status === "paused" ? <Button size="sm" onClick={() => act.mutate({ id: run.id, action: "resume", resend: true }, { onError: fail })}>{t("studio.resume")}</Button> : null}
            {active ? <Button size="sm" variant="danger" onClick={() => act.mutate({ id: run.id, action: "cancel" }, { onError: fail })}>{t("common.cancel")}</Button> : null}
          </div>
          {approvals.map((a) => (
            <div key={a.id} className="flex flex-wrap items-center gap-2 rounded-nx-md border border-nx-warning bg-nx-warning-bg p-2 text-sm" data-testid="test-approval">
              <strong className="text-nx-warning">{t("studio.needsApproval")}</strong>
              <span dir="auto" className="min-w-0 flex-1 whitespace-pre-wrap">{typeof a.input.message === "string" ? a.input.message : <Ltr>{`${a.tool} ${JSON.stringify(a.input)}`}</Ltr>}</span>
              {can("approvals:decide") ? (
                <>
                  <Button size="sm" variant="primary" onClick={() => decide.mutate({ id: a.id, approve: true }, { onError: fail })} data-testid="test-approve"><Check className="size-3.5" aria-hidden="true" />{t("studio.approve")}</Button>
                  <Button size="sm" variant="danger" onClick={() => decide.mutate({ id: a.id, approve: false }, { onError: fail })} data-testid="test-reject"><X className="size-3.5" aria-hidden="true" />{t("studio.reject")}</Button>
                </>
              ) : null}
            </div>
          ))}
          {run.output !== null ? <pre dir="auto" className="max-h-40 overflow-auto whitespace-pre-wrap rounded-nx-md bg-nx-surface-2 p-2 text-sm" data-testid="test-output">{run.output}</pre> : null}
          {run.error ? <p role="alert" className="text-sm text-nx-danger"><Ltr>{run.error.code}</Ltr> — {run.error.message}</p> : null}
        </div>
      ) : null}
    </section>
  );
}
