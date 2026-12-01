import { Trash2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Badge, type Tone } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Ltr } from "@/components/ui/Ltr";
import { toast } from "@/components/ui/Toast";
import { formatDateTime } from "@/lib/format";
import { ApiError } from "../backend/api/client";
import { useConnectionAction, useConnectionStatus } from "../backend/api/queries";
import type { Connection } from "../backend/api/schemas";
import { useSession } from "../backend/store/session";
import { choiceOf } from "./connectionChoice";

const TONE: Record<string, Tone> = { ok: "success", busy: "info", waiting_for_user: "warning", degraded: "warning", unavailable: "danger", not_configured: "neutral" };
const SUPPORT_TONE: Record<string, Tone> = { supported: "success", partial: "warning", unsupported: "neutral", not_verified: "neutral" };
const CAPS = ["streaming", "native_tool_calling", "structured_output", "multimodal_input", "usage_reporting", "agent_mode"] as const;

/** One stored connection with its live health and honest capabilities (unknown stays "not verified"). */
export function ConnectionRow({ conn }: { conn: Connection }) {
  const { t } = useTranslation();
  const status = useConnectionStatus(conn.id);
  const act = useConnectionAction();
  const canWrite = useSession((s) => s.can("connections:write"));
  const health = status.data?.health;
  const caps = status.data?.capabilities;
  const detail = String(conn.config.adapter_id ?? conn.config.model ?? "");

  return (
    <li className="flex flex-col gap-3 py-4" data-testid="platform-connection" data-kind={conn.kind}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{conn.name}</span>
        <Badge tone="neutral">{t(`platform.kind.${choiceOf(conn) === "claude" ? "claude" : conn.kind}`)}</Badge>
        {detail ? <Ltr className="text-nx-muted">{detail}</Ltr> : null}
        {!conn.enabled ? <Badge tone="neutral">{t("platform.disabled")}</Badge> : null}
        {health ? <Badge tone={TONE[health.state] ?? "neutral"}>{t(`platform.health.${health.state}`)}{health.detail ? ` · ${t(`platform.detail.${health.detail}`, { defaultValue: health.detail })}` : ""}</Badge> : null}
        {conn.terms_confirmed_at ? <span className="text-xs text-nx-muted">{t("terms.confirmedAt", { date: formatDateTime(conn.terms_confirmed_at) })}</span> : null}
        {canWrite ? (
          <span className="ms-auto flex gap-1">
            <Button size="sm" variant="ghost" onClick={() => act.mutate({ id: conn.id, enabled: !conn.enabled })}>{conn.enabled ? t("platform.disable") : t("platform.enable")}</Button>
            <Button size="sm" variant="ghost" aria-label={t("platform.remove", { name: conn.name })}
              onClick={() => window.confirm(t("platform.removeConfirm", { name: conn.name })) && act.mutate({ id: conn.id, remove: true }, { onError: (e) => toast("danger", e instanceof ApiError ? t(`platform.errors.${e.code}`, { defaultValue: e.message }) : t("errors.generic")) })}>
              <Trash2 className="size-3.5" aria-hidden="true" />
            </Button>
          </span>
        ) : null}
      </div>
      {caps ? (
        <dl className="flex flex-wrap gap-x-4 gap-y-1 text-xs" data-testid="capabilities">
          {CAPS.map((k) => (
            <div key={k} className="flex items-center gap-1">
              <dt className="text-nx-muted">{t(`platform.cap.${k}`)}</dt>
              <dd><Badge tone={SUPPORT_TONE[caps[k]] ?? "neutral"}>{t(`platform.support.${caps[k]}`)}</Badge></dd>
            </div>
          ))}
          <div className="flex items-center gap-1"><dt className="text-nx-muted">{t("platform.cap.max_concurrency")}</dt><dd>{caps.max_concurrency}</dd></div>
        </dl>
      ) : null}
      {conn.kind === "browser_session" ? <p className="text-xs text-nx-muted">{t("platform.browserNote")}</p> : null}
    </li>
  );
}
