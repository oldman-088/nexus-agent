import { Plus } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { useConnections } from "../backend/api/queries";
import { useSession } from "../backend/store/session";
import { AddConnectionDialog } from "./AddConnectionDialog";
import { ConnectionRow } from "./ConnectionRow";

/** Connections stored in the platform database. Agents are assigned one of these. */
export function PlatformConnectionsCard() {
  const { t } = useTranslation();
  const conns = useConnections();
  const canWrite = useSession((s) => s.can("connections:write"));
  const [open, setOpen] = useState(false);
  return (
    <Card aria-labelledby="platform-title">
      <CardHeader
        id="platform-title"
        title={t("platform.title")}
        description={t("platform.description")}
        actions={canWrite ? <Button variant="primary" onClick={() => setOpen(true)} data-testid="add-connection"><Plus className="size-4" aria-hidden="true" />{t("platform.add")}</Button> : undefined}
      />
      <CardBody>
        {conns.isPending ? <LoadingRows rows={2} /> : conns.isError ? <ErrorState message={t("errors.generic")} onRetry={() => void conns.refetch()} /> : conns.data.connections.length === 0 ? (
          <EmptyState title={t("platform.emptyTitle")} description={t("platform.emptyHelp")} />
        ) : (
          <ul className="divide-y divide-nx-border" data-testid="platform-list">{conns.data.connections.map((c) => <ConnectionRow key={c.id} conn={c} />)}</ul>
        )}
      </CardBody>
      <AddConnectionDialog open={open} onOpenChange={setOpen} apiEnabled={conns.data?.api_enabled ?? false} />
    </Card>
  );
}
