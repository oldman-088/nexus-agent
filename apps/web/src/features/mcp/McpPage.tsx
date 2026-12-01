import { Plus, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input, Select, Textarea } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { PageHeader } from "@/components/ui/Page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { formatRelative } from "@/lib/format";
import { ServerSchema, usePlatform, usePlatformAction } from "../backend/api/platformQueries";
import { useSession } from "../backend/store/session";
import { Playground } from "./Playground";

const BLANK = { name: "", slug: "", transport: "http", url: "", code: "" };

function AddServer() {
  const { t } = useTranslation();
  const act = usePlatformAction();
  const [form, setForm] = useState(BLANK);
  const set = (patch: Partial<typeof BLANK>): void => setForm((f) => ({ ...f, ...patch }));
  return (
    <Card aria-labelledby="add-server">
      <CardHeader id="add-server" title={t("mcp.add")} description={t("mcp.addHelp")} />
      <CardBody>
        <form className="grid gap-3 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); act.mutate({ path: "/mcp/servers", body: form }, { onSuccess: () => setForm(BLANK) }); }}>
          <Field label={t("mcp.name")}>{(id) => <Input id={id} required maxLength={120} value={form.name} onChange={(e) => set({ name: e.target.value })} data-testid="mcp-name" />}</Field>
          <Field label={t("mcp.slug")} hint={t("mcp.slugHint")}>{(id) => <Input id={id} required dir="ltr" pattern="[a-z][a-z0-9_]{0,19}" value={form.slug} onChange={(e) => set({ slug: e.target.value })} data-testid="mcp-slug" />}</Field>
          <Field label={t("mcp.transport")}>{(id) => <Select id={id} value={form.transport} onChange={(e) => set({ transport: e.target.value })}><option value="http">{t("mcp.http")}</option><option value="stdio">{t("mcp.stdio")}</option></Select>}</Field>
          <div className="md:col-span-3">
            {form.transport === "http" ? (
              <Field label={t("mcp.url")}>{(id) => <Input id={id} required dir="ltr" type="url" value={form.url} onChange={(e) => set({ url: e.target.value })} data-testid="mcp-url" />}</Field>
            ) : (
              <Field label={t("mcp.code")} hint={t("mcp.codeHint")}>{(id) => <Textarea id={id} required dir="ltr" rows={8} spellCheck={false} className="font-mono text-xs" value={form.code} onChange={(e) => set({ code: e.target.value })} />}</Field>
            )}
          </div>
          <Button type="submit" variant="primary" disabled={act.isPending} className="self-start" data-testid="mcp-add"><Plus className="size-4" aria-hidden="true" />{act.isPending ? t("common.loading") : t("mcp.add")}</Button>
        </form>
      </CardBody>
    </Card>
  );
}

export function McpPage() {
  const { t } = useTranslation();
  const servers = usePlatform("/mcp/servers", z.object({ servers: z.array(ServerSchema) }));
  const act = usePlatformAction();
  const canManage = useSession((s) => s.can("connections:write"));
  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6">
      <PageHeader title={t("mcp.title")} subtitle={t("mcp.subtitle")} />
      {servers.isPending ? <LoadingRows /> : servers.isError ? <ErrorState message={t("errors.generic")} onRetry={() => void servers.refetch()} /> : servers.data.servers.length === 0 ? (
        <EmptyState title={t("mcp.emptyTitle")} description={t("mcp.emptyHelp")} />
      ) : (
        <ul className="flex flex-col gap-4">
          {servers.data.servers.map((s) => (
            <li key={s.id}>
              <Card data-testid="mcp-server">
                <CardBody className="flex flex-col gap-3">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="font-semibold">{s.name}</h2><Ltr>{s.slug}</Ltr>
                    <Badge tone={s.status === "ok" ? "success" : s.status === "error" ? "danger" : "neutral"}><span data-testid="mcp-status" data-status={s.status}>{t(`mcp.status.${s.status}`)}</span></Badge>
                    {!s.enabled ? <Badge>{t("mcp.disabled")}</Badge> : null}
                    <span className="text-xs text-nx-muted">{formatRelative(s.checked_at)}</span>
                    <span className="flex-1" />
                    {canManage ? (
                      <>
                        <Button size="sm" disabled={act.isPending} onClick={() => act.mutate({ path: `/mcp/servers/${s.id}/check` })}><RefreshCw className="size-3.5" aria-hidden="true" />{t("mcp.check")}</Button>
                        <Button size="sm" variant="ghost" onClick={() => act.mutate({ path: `/mcp/servers/${s.id}/toggle` })}>{s.enabled ? t("mcp.disable") : t("mcp.enable")}</Button>
                        <Button size="sm" variant="ghost" aria-label={t("mcp.deleteNamed", { name: s.name })} onClick={() => window.confirm(t("mcp.deleteConfirm", { name: s.name })) && act.mutate({ path: `/mcp/servers/${s.id}`, method: "DELETE" })}><Trash2 className="size-3.5" aria-hidden="true" /></Button>
                      </>
                    ) : null}
                  </div>
                  {s.detail ? <p className="text-sm text-nx-danger" dir="auto">{s.detail}</p> : null}
                  <ul className="flex flex-col gap-1" aria-label={t("mcp.tools")}>
                    {s.tools.map((tool) => <li key={tool.name} className="text-sm"><Ltr>{tool.registry_name}</Ltr> <span className="text-nx-muted" dir="auto">{tool.description}</span></li>)}
                  </ul>
                  {canManage && s.status === "ok" ? <Playground server={s} /> : null}
                </CardBody>
              </Card>
            </li>
          ))}
        </ul>
      )}
      {canManage ? <AddServer /> : null}
    </div>
  );
}
