import { Search, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input, Select, Textarea } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { PageHeader } from "@/components/ui/Page";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { formatNumber } from "@/lib/format";
import { BaseSchema, DocumentSchema, HitSchema, usePlatform, usePlatformAction } from "../backend/api/platformQueries";
import { api } from "../backend/api/client";
import { useSession } from "../backend/store/session";

function Base({ id, canWrite }: { id: string; canWrite: boolean }) {
  const { t } = useTranslation();
  const docs = usePlatform(`/knowledge-bases/${id}/documents`, z.object({ documents: z.array(DocumentSchema) }));
  const act = usePlatformAction();
  const [name, setName] = useState("");
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [hits, setHits] = useState<z.infer<typeof HitSchema>[] | null>(null);
  const search = async (): Promise<void> =>
    setHits((await api(`/knowledge-bases/${id}/search`, z.object({ results: z.array(HitSchema) }), { method: "POST", body: { query } })).results);
  return (
    <div className="flex flex-col gap-4">
      <Card aria-labelledby="search">
        <CardHeader id="search" title={t("knowledge.search")} />
        <CardBody className="flex flex-col gap-3">
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (query.trim()) void search(); }}>
            <Input aria-label={t("knowledge.query")} value={query} onChange={(e) => setQuery(e.target.value)} dir="auto" data-testid="kb-query" />
            <Button type="submit" variant="primary" data-testid="kb-search"><Search className="size-4" aria-hidden="true" />{t("knowledge.search")}</Button>
          </form>
          {hits ? (
            hits.length === 0 ? <p className="text-sm text-nx-muted">{t("knowledge.noHits")}</p> : (
              <ol className="flex flex-col gap-2" data-testid="kb-results">
                {hits.map((h, i) => (
                  <li key={i} className="rounded-nx-md border border-nx-border p-3 text-sm">
                    <p className="whitespace-pre-wrap" dir="auto">{h.text}</p>
                    <p className="mt-2 text-xs text-nx-muted" data-testid="citation">{t("knowledge.source")}: <Ltr>{h.source.document}</Ltr> · {t("knowledge.chunk", { n: h.source.chunk })} · {t("knowledge.score", { score: formatNumber(h.score) })}</p>
                  </li>
                ))}
              </ol>
            )
          ) : null}
        </CardBody>
      </Card>
      <Card aria-labelledby="docs">
        <CardHeader id="docs" title={t("knowledge.documents")} />
        <CardBody className="flex flex-col gap-3">
          {docs.data?.documents.length === 0 ? <p className="text-sm text-nx-muted">{t("knowledge.noDocuments")}</p> : null}
          <ul className="flex flex-col gap-1" data-testid="kb-documents">
            {(docs.data?.documents ?? []).map((d) => (
              <li key={d.id} className="flex items-center gap-3 text-sm">
                <Ltr>{d.name}</Ltr><span className="text-xs text-nx-muted">{t("knowledge.chunks", { count: d.chunks })}</span><span className="flex-1" />
                {canWrite ? <Button size="sm" variant="ghost" aria-label={t("knowledge.deleteNamed", { name: d.name })} onClick={() => act.mutate({ path: `/documents/${d.id}`, method: "DELETE" })}><Trash2 className="size-3.5" aria-hidden="true" /></Button> : null}
              </li>
            ))}
          </ul>
          {canWrite ? (
            <form className="flex flex-col gap-2 border-t border-nx-border pt-3" onSubmit={(e) => { e.preventDefault(); act.mutate({ path: `/knowledge-bases/${id}/documents`, body: { name, text } }, { onSuccess: () => { setName(""); setText(""); } }); }}>
              <Field label={t("knowledge.upload")} hint={t("knowledge.textOnly")}>
                {(fid) => <input id={fid} type="file" accept=".txt,.md,.csv,.json,.yaml,.yml,text/*" className="text-sm" data-testid="kb-file"
                  onChange={(e) => { const f = e.target.files?.[0]; if (f) void f.text().then((x) => { setName(f.name); setText(x); }); }} />}
              </Field>
              <Field label={t("knowledge.documentName")}>{(fid) => <Input id={fid} required maxLength={200} value={name} onChange={(e) => setName(e.target.value)} dir="auto" data-testid="kb-doc-name" />}</Field>
              <Field label={t("knowledge.text")}>{(fid) => <Textarea id={fid} required rows={4} value={text} onChange={(e) => setText(e.target.value)} dir="auto" data-testid="kb-doc-text" />}</Field>
              <Button type="submit" variant="primary" className="self-start" disabled={act.isPending} data-testid="kb-add">{t("knowledge.add")}</Button>
            </form>
          ) : null}
        </CardBody>
      </Card>
    </div>
  );
}

export function KnowledgePage() {
  const { t } = useTranslation();
  const bases = usePlatform("/knowledge-bases", z.object({ knowledge_bases: z.array(BaseSchema) }));
  const act = usePlatformAction();
  const canWrite = useSession((s) => s.can("agents:write"));
  const [chosen, setChosen] = useState<string>("");
  const [name, setName] = useState("");
  const list = bases.data?.knowledge_bases ?? [];
  const current = list.find((b) => b.id === chosen) ?? list[0];
  return (
    <div className="mx-auto flex max-w-4xl flex-col gap-6">
      <PageHeader title={t("knowledge.title")} subtitle={t("knowledge.subtitle")} />
      {canWrite ? (
        <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); act.mutate({ path: "/knowledge-bases", body: { name } }, { onSuccess: (r) => { setName(""); setChosen((r as { id: string }).id); } }); }}>
          <Input aria-label={t("knowledge.newName")} placeholder={t("knowledge.newName")} required maxLength={120} className="max-w-72" value={name} onChange={(e) => setName(e.target.value)} dir="auto" data-testid="kb-name" />
          <Button type="submit" data-testid="kb-create">{t("knowledge.create")}</Button>
        </form>
      ) : null}
      {bases.isPending ? <LoadingRows /> : bases.isError ? <ErrorState message={t("errors.generic")} onRetry={() => void bases.refetch()} /> : !current ? (
        <EmptyState title={t("knowledge.emptyTitle")} description={t("knowledge.emptyHelp")} />
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <Select aria-label={t("knowledge.choose")} className="max-w-72" value={current.id} onChange={(e) => setChosen(e.target.value)}>
              {list.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </Select>
            {canWrite ? <Button size="sm" variant="ghost" onClick={() => window.confirm(t("knowledge.deleteConfirm", { name: current.name })) && act.mutate({ path: `/knowledge-bases/${current.id}`, method: "DELETE" })}><Trash2 className="size-4" aria-hidden="true" />{t("knowledge.deleteBase")}</Button> : null}
          </div>
          <Base key={current.id} id={current.id} canWrite={canWrite} />
        </>
      )}
    </div>
  );
}
