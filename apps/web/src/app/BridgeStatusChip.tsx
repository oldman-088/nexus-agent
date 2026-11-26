import { useTranslation } from "react-i18next";
import { Badge, type Tone } from "@/components/ui/Badge";
import { useBridgeAuth } from "@/features/bridge/store/bridgeAuth";
import { type EventStreamStatus, useEventStream } from "@/features/bridge/store/connection";

const TONE: Record<EventStreamStatus, Tone> = { idle: "neutral", connecting: "warning", open: "success", closed: "danger", unauthorized: "danger" };

export function BridgeStatusChip() {
  const { t } = useTranslation();
  const status = useEventStream((s) => s.status);
  const token = useBridgeAuth((s) => s.token);
  const key = token ? status : "noToken";
  return (
    <div className="flex items-center gap-2 text-sm" role="status" aria-live="polite">
      <span className="text-nx-muted">{t("bridge.label")}</span>
      <Badge tone={token ? TONE[status] : "warning"}>{t(`bridge.status.${key}`)}</Badge>
    </div>
  );
}
