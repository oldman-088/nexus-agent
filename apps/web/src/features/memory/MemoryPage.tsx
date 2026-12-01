import { Pencil, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input, Select, Textarea } from "@/components/ui/Field";
import { PageHeader } from "@/components/ui/Page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { formatDateTime } from "@/lib/format";
import { api } from "../backend/api/client";
import { MemorySchema, MemorySettingsSchema, usePlatform, usePlatformAction } from "../backend/api/platformQueries";
import { useAgents, useConnections } from "../backend/api/queries";
import { useTeams } from "../backend/api/teamQueries";
import { useSession } from "../backend/store/session";
import { RetentionCard } from "./RetentionCard";

type Row = z.infer<typeof MemorySchema>;
const SCOPES = ["organization", "user", "agent", "team"] as const;

export function MemoryPage() {
  const { t } = useTranslation();
  const memories = usePlatform("/memories", z.object({ memories: z.array(MemorySchema) }));
  const settings = usePlatform("/memory-settings", MemorySettingsSchema);
  const act = usePlatformAction();
  const can = useSession((s) => s.can);
  const agents = useAgents().data ?? [];
  const teams = useTeams().data ?? [];
  const connections = useConnections().data?.connections ?? [];
  const [scope, setScope] = useState<(typeof SCOPES)[number]>("organization");
  const [target, setTarget] = useState("");
  const [content, setContent] = useState("");
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<Row[] | null>(null);
  const [editing, setEditing] = useState<{ id: string; content: string } | null>(null);
  const targets = scope === "agent" ? agents.map((a) => [a.id, a.name]) : scope === "team" ? teams.map((x) => [x.id, x.name]) : [];
  const needsTarget = scope === "agent" || scope === "team";
  const scopeBody = { scope, scope_id: needsTarget ? target : null };
  const rows = found ?? memories.data?.memories ?? [];
  const nameOf = (m: Row): string => agents.find((a) => a.id === m.scope_id)?.name ?? teams.find((x) => x.id === m.scope_id)?.name ?? "";
  const search = async (): Promise<void> => setFound((await api("/memories/search", z.object({ results: z.array(MemorySchema) }), { method: "POST", body: { ...scopeBody, query } })).results);

  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6">
      <PageHeader title={t("memory.title")} subtitle={t("memory.subtitle")} />
      {settings.data ? <p className="text-xs text-nx-muted">{settings.data.embedder === "builtin-lexical-v1" ? t("memory.lexical") : t("memory.embedder", { name: settings.data.embedder })}</p> : null}
      <Card aria-labelledby="add">
        <CardHeader id="add" title={t("memory.addOrSearch")} />
        <CardBody className="flex flex-col gap-3">
          <div className="grid gap-3 md:grid-cols-2">
            <Field label={t("memory.scope")}>{(id) => <Select id={id} value={scope} onChange={(e) => { setScope(e.target.value as typeof scope); setTarget(""); setFound(null); }} data-testid="memory-scope">{SCOPES.map((s) => <option key={s} value={s}>{t(`memory.scopes.${s}`)}</option>)}</Select>}</Field>
            {needsTarget ? <Field label={t("memory.target")}>{(id) => <Select id={id} value={target} onChange={(e) => setTarget(e.target.value)}><option value="">{t("studio.choose")}</option>{targets.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>}</Field> : null}
          </div>
          <form className="flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); act.mutate({ path: "/memories", body: { ...scopeBody, content } }, { onSuccess: () => { setContent(""); setFound(null); } }); }}>
            <Field label={t("memory.content")}>{(id) => <Textarea id={id} required rows={2} maxLength={4000} dir="auto" value={content} onChange={(e) => setContent(e.target.value)} data-testid="memory-content" />}</Field>
            <Button type="submit" variant="primary" className="self-start" disabled={!can(scope === "organization" ? "settings:write" : "agents:write") || (needsTarget && !target)} data-testid="memory-add">{t("memory.add")}</Button>
          </form>
          <form className="flex gap-2 border-t border-nx-border pt-3" onSubmit={(e) => { e.preventDefault(); if (query.trim() && (!needsTarget || target)) void search(); }}>
            <Input aria-label={t("memory.query")} placeholder={t("memory.query")} value={query} onChange={(e) => { setQuery(e.target.value); if (!e.target.value) setFound(null); }} dir="auto" data-testid="memory-query" />
            <Button type="submit" data-testid="memory-search">{t("memory.search")}</Button>
            {found ? <Button variant="ghost" onClick={() => { setFound(null); setQuery(""); }}>{t("memory.showAll")}</Button> : null}
          </form>
        </CardBody>
      </Card>
      {memories.isPending ? <LoadingRows /> : memories.isError ? <ErrorState message={t("errors.generic")} onRetry={() => void memories.refetch()} /> : rows.length === 0 ? (
        <EmptyState title={found ? t("knowledge.noHits") : t("memory.emptyTitle")} description={found ? undefined : t("memory.emptyHelp")} />
      ) : (
        <ul className="flex flex-col gap-2" data-testid="memory-list">
          {rows.map((m) => (
            <li key={m.id} className="rounded-nx-lg border border-nx-border bg-nx-surface p-3">
              <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-nx-muted">
                <Badge tone="info">{t(`memory.scopes.${m.scope}`)}</Badge><span>{nameOf(m)}</span><span>{formatDateTime(m.created_at)}</span>
                {m.expires_at ? <span>{t("memory.expires", { date: formatDateTime(m.expires_at) })}</span> : null}
                <span className="flex-1" />
                <Button size="sm" variant="ghost" aria-label={t("memory.edit")} onClick={() => setEditing({ id: m.id, content: m.content })}><Pencil className="size-3.5" aria-hidden="true" /></Button>
                <Button size="sm" variant="ghost" aria-label={t("memory.delete")} data-testid="memory-delete" onClick={() => act.mutate({ path: `/memories/${m.id}`, method: "DELETE" }, { onSuccess: () => setFound(null) })}><Trash2 className="size-3.5" aria-hidden="true" /></Button>
              </div>
              {editing?.id === m.id ? (
                <form className="flex flex-col gap-2" onSubmit={(e) => { e.preventDefault(); act.mutate({ path: `/memories/${m.id}`, method: "PUT", body: { content: editing.content } }, { onSuccess: () => { setEditing(null); setFound(null); } }); }}>
                  <Textarea aria-label={t("memory.content")} rows={2} dir="auto" value={editing.content} onChange={(e) => setEditing({ ...editing, content: e.target.value })} data-testid="memory-edit-content" />
                  <Button type="submit" size="sm" variant="primary" className="self-start">{t("common.save")}</Button>
                </form>
              ) : <p className="whitespace-pre-wrap text-sm" dir="auto">{m.content}</p>}
            </li>
          ))}
        </ul>
      )}
      {settings.data && can("settings:write") ? <RetentionCard key={JSON.stringify(settings.data)} settings={settings.data} local={connections.filter((c) => c.kind === "local")} /> : null}
    </div>
  );
}
