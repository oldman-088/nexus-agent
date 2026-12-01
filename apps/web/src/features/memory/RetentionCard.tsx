import { useState } from "react";
import { useTranslation } from "react-i18next";
import type { z } from "zod";
import { Button } from "@/components/ui/Button";
import { Card, CardBody, CardHeader } from "@/components/ui/Card";
import { Field, Input, Select } from "@/components/ui/Field";
import { toast } from "@/components/ui/Toast";
import { type MemorySettingsSchema, usePlatformAction } from "../backend/api/platformQueries";
import type { Connection } from "../backend/api/schemas";

const SCOPES = ["conversation", "agent", "team", "user", "organization"] as const;

/** Retention per scope and the embedding model. */
export function RetentionCard({ settings, local }: { settings: z.infer<typeof MemorySettingsSchema>; local: Connection[] }) {
  const { t } = useTranslation();
  const act = usePlatformAction();
  const [days, setDays] = useState<Record<string, string>>(Object.fromEntries(SCOPES.map((s) => [s, String(settings.retention_days[s] ?? "")])));
  const [connection, setConnection] = useState(settings.embedding_connection_id ?? "");
  const [model, setModel] = useState(settings.embedding_model);
  const save = (): void =>
    act.mutate(
      { path: "/memory-settings", method: "PUT", body: { retention_days: Object.fromEntries(SCOPES.map((s) => [s, days[s] ? Number(days[s]) : null])), embedding_connection_id: connection || null, embedding_model: model } },
      { onSuccess: () => toast("success", t("common.saved")) },
    );
  return (
    <Card aria-labelledby="retention">
      <CardHeader id="retention" title={t("memory.retention")} description={t("memory.retentionHelp")} />
      <CardBody>
        <form className="grid gap-3 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); save(); }}>
          {SCOPES.map((s) => (
            <Field key={s} label={t(`memory.scopes.${s}`)}>{(id) => <Input id={id} type="number" min={1} max={3650} value={days[s] ?? ""} onChange={(e) => setDays({ ...days, [s]: e.target.value })} data-testid={`retention-${s}`} />}</Field>
          ))}
          <Field label={t("memory.embeddingConnection")} hint={t("memory.embeddingHint")}>{(id) => <Select id={id} value={connection} onChange={(e) => setConnection(e.target.value)}><option value="">{t("memory.builtin")}</option>{local.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>}</Field>
          {connection ? <Field label={t("memory.embeddingModel")}>{(id) => <Input id={id} dir="ltr" required value={model} onChange={(e) => setModel(e.target.value)} />}</Field> : null}
          <Button type="submit" variant="primary" className="self-end" data-testid="retention-save">{t("common.save")}</Button>
        </form>
      </CardBody>
    </Card>
  );
}
