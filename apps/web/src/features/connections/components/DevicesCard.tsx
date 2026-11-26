import { RefreshCw, Trash2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { useDevices, useRevokeDevice, useRotateDevice } from "@/features/bridge/api/queries";
import { formatRelative } from "@/lib/format";

export function DevicesCard() {
  const { t } = useTranslation();
  const devices = useDevices();
  const revoke = useRevokeDevice();
  const rotate = useRotateDevice();
  return (
    <Card aria-labelledby="devices-title">
      <CardHeader id="devices-title" title={t("devices.title")} description={t("devices.description")} />
      <CardBody>
        {devices.isPending ? (
          <LoadingRows rows={2} />
        ) : devices.isError ? (
          <ErrorState message={t("errors.bridgeUnreachable")} offline onRetry={() => void devices.refetch()} />
        ) : devices.data.length === 0 ? (
          <EmptyState title={t("devices.empty")} />
        ) : (
          <ul className="flex flex-col divide-y divide-nx-border">
            {devices.data.map((d) => (
              <li key={d.device_id} className="flex flex-wrap items-center gap-3 py-3">
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{d.name}</p>
                  <p className="text-xs text-nx-muted">
                    <Ltr>{d.device_id}</Ltr> · {t("devices.tabs", { count: d.connected_tabs })} · {t("devices.lastSeen")} {formatRelative(d.last_seen_at)}
                  </p>
                </div>
                <Button
                  size="sm"
                  onClick={() =>
                    rotate.mutate(d.device_id, {
                      onSuccess: (r) => toast(r.delivered ? "success" : "info", r.delivered ? t("devices.rotated") : t("devices.rotateLater")),
                    })
                  }
                >
                  <RefreshCw className="size-3.5" aria-hidden="true" />
                  {t("devices.rotate")}
                </Button>
                <Button
                  size="sm"
                  variant="danger"
                  onClick={() => {
                    if (window.confirm(t("devices.revokeConfirm", { name: d.name }))) {
                      revoke.mutate(d.device_id, { onSuccess: () => toast("success", t("devices.revoked")) });
                    }
                  }}
                >
                  <Trash2 className="size-3.5" aria-hidden="true" />
                  {t("devices.revoke")}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </CardBody>
    </Card>
  );
}
