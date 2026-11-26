import { Trash2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Ltr } from "@/components/ui/Ltr";
import { EmptyState, LoadingRows } from "@/components/ui/States";
import { useConnections, useDeleteConnection } from "@/features/bridge/api/queries";
import { TAB_STATES, type TabState } from "@/features/bridge/api/schemas";
import { TabStateBadge } from "./TabStateBadge";

export function SavedConnectionsCard() {
  const { t } = useTranslation();
  const conns = useConnections();
  const remove = useDeleteConnection();
  return (
    <Card aria-labelledby="saved-title">
      <CardHeader id="saved-title" title={t("saved.title")} description={t("saved.description")} />
      <CardBody>
        {conns.isPending ? (
          <LoadingRows rows={2} />
        ) : !conns.data || conns.data.length === 0 ? (
          <EmptyState title={t("saved.empty")} />
        ) : (
          <ul className="flex flex-col divide-y divide-nx-border">
            {conns.data.map((c) => (
              <li key={c.connection_id} className="flex flex-wrap items-center gap-3 py-3" data-testid="saved-connection">
                <div className="min-w-0 flex-1">
                  <p className="font-medium">{c.name}</p>
                  <p className="text-xs text-nx-muted">
                    <Ltr>{c.adapter_id}</Ltr>
                  </p>
                </div>
                {(TAB_STATES as readonly string[]).includes(c.state) ? <TabStateBadge state={c.state as TabState} /> : null}
                <Button size="sm" variant="ghost" aria-label={t("saved.remove", { name: c.name })} onClick={() => remove.mutate(c.connection_id)}>
                  <Trash2 className="size-3.5" aria-hidden="true" />
                </Button>
              </li>
            ))}
          </ul>
        )}
      </CardBody>
    </Card>
  );
}
