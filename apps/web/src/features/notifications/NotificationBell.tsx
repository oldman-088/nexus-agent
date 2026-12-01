import { Bell } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";
import { z } from "zod";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { formatNumber, formatRelative } from "@/lib/format";
import { NotificationSchema, usePlatform, usePlatformAction } from "../backend/api/platformQueries";

export function NotificationBell() {
  const { t } = useTranslation();
  const list = usePlatform("/notifications", z.object({ notifications: z.array(NotificationSchema) }), true, 30_000).data?.notifications ?? [];
  const unread = list.filter((n) => !n.read).length;
  const act = usePlatformAction();
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button size="sm" variant="ghost" aria-label={t("notifications.open", { count: unread })} onClick={() => setOpen(true)} data-testid="notification-bell">
        <Bell className="size-4" aria-hidden="true" />
        {unread > 0 ? <span className="rounded-full bg-nx-warning-bg px-1.5 text-xs font-semibold text-nx-warning" data-testid="notification-count">{formatNumber(unread)}</span> : null}
      </Button>
      {open ? (
        <Dialog open onOpenChange={(o) => { if (!o) { setOpen(false); if (unread) act.mutate({ path: "/notifications/read" }); } }} title={t("notifications.title")}>
          <ul className="flex flex-col gap-2 p-5 text-sm" data-testid="notification-list">
            {list.length === 0 ? <li className="text-nx-muted">{t("notifications.empty")}</li> : null}
            {list.map((n) => (
              <li key={n.id} className="rounded-nx-md border border-nx-border p-3">
                <Link to={n.link} onClick={() => setOpen(false)} className={n.read ? "text-nx-muted" : "font-medium"} dir="auto">{t(`notifications.kind.${n.kind}`, n.params)}</Link>
                <p className="text-xs text-nx-muted">{formatRelative(n.created_at)}</p>
              </li>
            ))}
          </ul>
        </Dialog>
      ) : null}
    </>
  );
}
