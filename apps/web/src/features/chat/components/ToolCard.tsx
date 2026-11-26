import { Calculator, Clock, Globe, Search, Wrench } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Ltr } from "@/components/ui/Ltr";
import { formatDuration } from "@/lib/format";
import type { StepStatus, ToolStep } from "../derive";

const TONE: Record<StepStatus, Tone> = { waiting_approval: "warning", running: "info", completed: "success", failed: "danger", rejected: "danger" };
const ICON = { calculator: Calculator, current_time: Clock, http_get: Globe, knowledge_search: Search } as const;

const json = (v: unknown): string => JSON.stringify(v, null, 2);

function Pre({ children }: { children: ReactNode }) {
  return (
    <pre dir="ltr" className="max-h-60 overflow-auto whitespace-pre-wrap rounded-nx-sm bg-nx-surface-2 p-2 font-mono text-xs">
      {children}
    </pre>
  );
}

/** One renderer per tool; unknown tools fall back to the default JSON view. */
function Body({ step }: { step: ToolStep }) {
  const { t } = useTranslation();
  const out = step.output;
  if (step.status === "failed" || step.status === "rejected")
    return (
      <p className="text-sm text-nx-danger">
        {t(`chat.toolError.${step.errorCode}`, { defaultValue: step.errorMessage ?? t("errors.generic") })}
      </p>
    );
  switch (step.tool) {
    case "calculator":
      return out ? (
        <p dir="ltr" className="font-mono text-sm">
          {String(step.input.expression ?? out.expression)} = <strong>{String(out.result)}</strong>
        </p>
      ) : null;
    case "current_time":
      return out ? (
        <p dir="ltr" className="font-mono text-sm">
          {String(out.iso)} <span className="text-nx-muted">({String(out.timezone)})</span>
        </p>
      ) : null;
    case "http_get":
      return (
        <div className="flex flex-col gap-2">
          <p className="text-xs">
            <Ltr>{String(step.input.url ?? "")}</Ltr>
          </p>
          {out ? (
            <>
              <p className="text-xs text-nx-muted">
                HTTP <Ltr>{String(out.status)}</Ltr> · <Ltr>{String(out.content_type ?? "")}</Ltr>
                {out.truncated ? ` · ${t("chat.truncated")}` : ""}
              </p>
              <Pre>{String(out.body ?? "")}</Pre>
            </>
          ) : null}
        </div>
      );
    case "knowledge_search":
      return out ? <p className="text-sm text-nx-muted">{t("chat.knowledgeNotConfigured")}</p> : null;
    default:
      return (
        <div className="flex flex-col gap-2">
          <Pre>{json(step.input)}</Pre>
          {out ? <Pre>{json(out)}</Pre> : null}
        </div>
      );
  }
}

export function ToolCard({ step, actions }: { step: ToolStep; actions?: ReactNode }) {
  const { t } = useTranslation();
  const Icon = (ICON as Record<string, typeof Wrench>)[step.tool] ?? Wrench;
  return (
    <details open={step.status !== "completed"} className="rounded-nx-md border border-nx-border bg-nx-surface" data-testid="tool-card" data-tool={step.tool} data-status={step.status}>
      <summary className="flex cursor-pointer flex-wrap items-center gap-2 px-3 py-2 text-sm">
        <Icon className="size-4 text-nx-muted" aria-hidden="true" />
        <Ltr>{step.tool}</Ltr>
        <Badge tone={TONE[step.status]}>{t(`chat.step.${step.status}`)}</Badge>
        {step.durationMs !== null && step.durationMs > 0 ? <span className="text-xs text-nx-muted">{formatDuration(step.durationMs)}</span> : null}
      </summary>
      <div className="flex flex-col gap-3 border-t border-nx-border px-3 py-3">
        <Body step={step} />
        {actions}
      </div>
    </details>
  );
}
