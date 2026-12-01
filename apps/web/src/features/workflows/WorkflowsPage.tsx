import { Pencil, Plus, Trash2, Upload } from "lucide-react";
import { useRef } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { EmptyState, ErrorState, LoadingRows } from "@/components/ui/States";
import { toast } from "@/components/ui/Toast";
import { formatRelative } from "@/lib/format";
import { useSession } from "../backend/store/session";
import { useCreateWorkflow, useDeleteWorkflow, useTemplates, useWorkflows } from "./api";
import { fromText } from "./codec";
import type { Definition } from "./model";

/** List of workflows, the template gallery and import from a JSON or YAML file. */
export function WorkflowsPage() {
  const { t } = useTranslation();
  const workflows = useWorkflows();
  const templates = useTemplates();
  const create = useCreateWorkflow();
  const del = useDeleteWorkflow();
  const navigate = useNavigate();
  const canWrite = useSession((s) => s.can("workflows:write"));
  const file = useRef<HTMLInputElement>(null);
  const open = (name: string, definition?: Definition): void =>
    create.mutate({ name, definition }, { onSuccess: (w) => void navigate(`/workflows/${w.id}`), onError: (e) => toast("danger", e.message) });

  const onFile = async (chosen: File): Promise<void> => {
    try {
      open(chosen.name.replace(/\.(json|ya?ml)$/i, "").slice(0, 120) || t("studio.untitled"), fromText(await chosen.text()));
    } catch {
      toast("danger", t("studio.importFailed"));
    }
  };

  return (
    <div className="mx-auto flex max-w-5xl flex-col gap-6">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{t("studio.listTitle")}</h1>
          <p className="mt-1 text-sm text-nx-muted">{t("studio.listSubtitle")}</p>
        </div>
        {canWrite ? (
          <div className="flex gap-2">
            <input ref={file} type="file" accept=".json,.yaml,.yml" className="sr-only" aria-label={t("studio.import")} tabIndex={-1} data-testid="import-file"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) void onFile(f); e.target.value = ""; }} />
            <Button onClick={() => file.current?.click()}><Upload className="size-4" aria-hidden="true" />{t("studio.import")}</Button>
            <Button variant="primary" disabled={create.isPending} onClick={() => open(t("studio.untitled"))} data-testid="new-workflow"><Plus className="size-4" aria-hidden="true" />{t("studio.new")}</Button>
          </div>
        ) : null}
      </header>
      {workflows.isPending ? (
        <LoadingRows />
      ) : workflows.isError ? (
        <ErrorState message={t("errors.generic")} onRetry={() => void workflows.refetch()} />
      ) : workflows.data.length === 0 ? (
        <EmptyState title={t("studio.emptyTitle")} description={t("studio.emptyHelp")} />
      ) : (
        <ul className="grid gap-3 md:grid-cols-2" data-testid="workflow-list">
          {workflows.data.map((w) => (
            <li key={w.id}>
              <Card>
                <CardBody className="flex flex-wrap items-center gap-2">
                  <h2 className="min-w-0 flex-1 truncate font-semibold" dir="auto">{w.name}</h2>
                  <Badge tone={w.latest_version ? "success" : "neutral"}>{w.latest_version ? t("studio.versionN", { n: w.latest_version }) : t("studio.unpublished")}</Badge>
                  <p className="w-full text-xs text-nx-muted">{formatRelative(w.updated_at)}</p>
                  <Link to={`/workflows/${w.id}`} className="inline-flex h-8 items-center gap-1.5 rounded-nx-md border border-nx-border bg-nx-surface-2 px-3 text-sm hover:bg-nx-surface-3"><Pencil className="size-3.5" aria-hidden="true" />{t("studio.open")}</Link>
                  {canWrite ? (
                    <Button size="sm" variant="ghost" aria-label={t("studio.deleteWorkflow", { name: w.name })} onClick={() => window.confirm(t("studio.deleteConfirm", { name: w.name })) && del.mutate(w.id, { onError: (e) => toast("danger", e.message) })}>
                      <Trash2 className="size-4" aria-hidden="true" />
                    </Button>
                  ) : null}
                </CardBody>
              </Card>
            </li>
          ))}
        </ul>
      )}
      {canWrite ? (
        <Card aria-labelledby="gallery">
          <CardHeader id="gallery" title={t("studio.gallery")} description={t("studio.galleryHelp")} />
          <CardBody>
            <ul className="grid gap-3 md:grid-cols-2" data-testid="template-gallery">
              {(templates.data ?? []).map((x) => (
                <li key={x.key} className="flex flex-col items-start gap-2 rounded-nx-md border border-nx-border p-3">
                  <h3 className="font-medium">{t(`studio.template.${x.key}.name`)}</h3>
                  <p className="flex-1 text-sm text-nx-muted">{t(`studio.template.${x.key}.description`)}</p>
                  <Button size="sm" disabled={create.isPending} onClick={() => open(t(`studio.template.${x.key}.name`), x.definition)} data-testid={`use-${x.key}`}>{t("studio.useTemplate")}</Button>
                </li>
              ))}
            </ul>
          </CardBody>
        </Card>
      ) : null}
    </div>
  );
}
