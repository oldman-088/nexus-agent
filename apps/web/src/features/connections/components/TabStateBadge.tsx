import { useTranslation } from "react-i18next";
import { Badge, type Tone } from "@/components/ui/Badge";
import type { TabState } from "@/features/bridge/api/schemas";

const TONE: Record<TabState, Tone> = {
  DISCONNECTED: "neutral",
  PAIRING_REQUIRED: "warning",
  CONNECTING: "info",
  CONNECTED: "info",
  AUTHENTICATED: "info",
  READY: "success",
  BUSY: "accent",
  WAITING_FOR_USER: "warning",
  RATE_LIMITED: "danger",
  SESSION_EXPIRED: "danger",
  PROVIDER_UNAVAILABLE: "danger",
  ERROR: "danger",
};

export function TabStateBadge({ state }: { state: TabState }) {
  const { t } = useTranslation();
  return (
    <Badge tone={TONE[state]}>
      <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
      {t(`tabState.${state}`)}
    </Badge>
  );
}
