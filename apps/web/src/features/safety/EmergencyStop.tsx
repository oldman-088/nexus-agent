import { OctagonX, ShieldCheck } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Input } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { useEmergency, useSetEmergency } from "../backend/api/teamQueries";
import { useSession } from "../backend/store/session";

/** Global emergency stop (needs `system:emergency_stop`). Engaging asks for confirmation; clearing does not restart anything. */
export function EmergencyStop({ compact = false }: { compact?: boolean }) {
  const { t } = useTranslation();
  const status = useEmergency();
  const set = useSetEmergency();
  const allowed = useSession((s) => s.can("system:emergency_stop"));
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const engaged = status.data?.engaged ?? false;
  if (!allowed) return null;
  const go = (engage: boolean): void =>
    set.mutate({ engaged: engage, reason }, { onSuccess: () => { setOpen(false); setReason(""); toast(engage ? "danger" : "success", engage ? t("safety.engagedToast") : t("safety.clearedToast")); }, onError: () => toast("danger", t("errors.generic")) });
  return (
    <>
      {engaged ? (
        <Button variant="secondary" size={compact ? "sm" : "md"} onClick={() => go(false)} disabled={set.isPending} data-testid="emergency-clear">
          <ShieldCheck className="size-4" aria-hidden="true" />
          {t("safety.clear")}
        </Button>
      ) : (
        <Button variant="danger" size={compact ? "sm" : "md"} onClick={() => setOpen(true)} data-testid="emergency-stop">
          <OctagonX className="size-4" aria-hidden="true" />
          {t("safety.stopAll")}
        </Button>
      )}
      {open ? (
        <Dialog open onOpenChange={(o) => (o ? undefined : setOpen(false))} title={t("safety.confirmTitle")} description={t("safety.confirmBody")} size="md">
          <div className="flex flex-col gap-4 p-5" data-testid="emergency-dialog">
            <Input aria-label={t("safety.reason")} placeholder={t("safety.reason")} value={reason} onChange={(e) => setReason(e.target.value)} dir="auto" maxLength={300} />
            <div className="flex gap-2">
              <Button variant="danger" onClick={() => go(true)} disabled={set.isPending} data-testid="emergency-confirm">{t("safety.confirm")}</Button>
              <Button variant="ghost" onClick={() => setOpen(false)}>{t("common.cancel")}</Button>
            </div>
          </div>
        </Dialog>
      ) : null}
    </>
  );
}

export function EmergencyBanner() {
  const { t } = useTranslation();
  const status = useEmergency();
  if (!status.data?.engaged) return null;
  return (
    <div role="alert" className="flex flex-wrap items-center gap-3 border-b border-nx-danger bg-nx-danger-bg px-4 py-2 text-sm text-nx-danger" data-testid="emergency-banner">
      <OctagonX className="size-4" aria-hidden="true" />
      <strong>{t("safety.bannerTitle")}</strong>
      <span className="flex-1">{t("safety.bannerBody")}</span>
      <EmergencyStop compact />
    </div>
  );
}
