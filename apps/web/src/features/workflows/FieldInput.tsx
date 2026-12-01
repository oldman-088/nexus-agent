import { useState } from "react";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Input, Select, Textarea } from "@/components/ui/Field";
import { BaseSchema, usePlatform } from "../backend/api/platformQueries";
import { useAgents, useTools } from "../backend/api/queries";
import { useTeams } from "../backend/api/teamQueries";
import { useWorkflows } from "./api";
import type { FieldSchema } from "./model";

interface Props {
  id: string;
  schema: FieldSchema;
  value: unknown;
  onChange(value: unknown): void;
  workflowId: string;
  disabled: boolean;
}

function JsonInput({ id, value, onChange, disabled }: Pick<Props, "id" | "value" | "onChange" | "disabled">) {
  const { t } = useTranslation();
  const [text, setText] = useState(() => JSON.stringify(value ?? {}, null, 2));
  const [bad, setBad] = useState(false);
  return (
    <>
      <Textarea
        id={id}
        dir="ltr"
        rows={4}
        className="font-mono text-xs"
        disabled={disabled}
        aria-invalid={bad}
        value={text}
        onChange={(e) => {
          setText(e.target.value);
          try {
            onChange(JSON.parse(e.target.value));
            setBad(false);
          } catch {
            setBad(true); // keep typing: the last valid value stays in the definition
          }
        }}
      />
      {bad ? <p role="alert" className="text-xs text-nx-danger">{t("studio.badJson")}</p> : null}
    </>
  );
}

function RefSelect({ id, value, onChange, disabled, options }: Pick<Props, "id" | "value" | "onChange" | "disabled"> & { options: Array<[string, string]> }) {
  const { t } = useTranslation();
  const current = String(value ?? "");
  return (
    <Select id={id} data-testid={`ref-${id}`} value={current} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
      <option value="">{t("studio.choose")}</option>
      {current && !options.some(([v]) => v === current) ? <option value={current}>{current}</option> : null}
      {options.map(([v, label]) => (
        <option key={v} value={v}>{label}</option>
      ))}
    </Select>
  );
}

/** One form control chosen from the field's JSON Schema (type, enum and the x-widget hint). */
export function FieldInput(props: Props) {
  const { id, schema, value, onChange, disabled, workflowId } = props;
  const { t } = useTranslation();
  const agents = useAgents().data ?? [];
  const teams = useTeams().data ?? [];
  const tools = useTools().data ?? [];
  const workflows = useWorkflows().data ?? [];
  const bases = usePlatform("/knowledge-bases", z.object({ knowledge_bases: z.array(BaseSchema) })).data?.knowledge_bases ?? [];
  const common = { id, disabled, "data-testid": `field-${schema.title}` };
  switch (schema["x-widget"]) {
    case "agent":
      return <RefSelect {...props} options={agents.map((a) => [a.id, a.name])} />;
    case "team":
      return <RefSelect {...props} options={teams.map((x) => [x.id, x.name])} />;
    case "tool":
      return <RefSelect {...props} options={tools.map((x) => [x.name, x.name])} />;
    case "workflow":
      return <RefSelect {...props} options={workflows.filter((w) => w.id !== workflowId && w.latest_version > 0).map((w) => [w.id, `${w.name} (v${w.latest_version})`])} />;
    case "knowledge":
      return <RefSelect {...props} options={bases.map((b) => [b.id, b.name])} />;
    case "json":
      return <JsonInput {...props} />;
    case "lines":
      return <Textarea {...common} dir="ltr" rows={2} value={(Array.isArray(value) ? value : []).join("\n")} onChange={(e) => onChange(e.target.value === "" ? [] : e.target.value.split("\n"))} />;
    case "code":
      return <Textarea {...common} dir="ltr" rows={8} spellCheck={false} className="font-mono text-xs" value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />;
    case "template":
      return <Textarea {...common} dir="auto" rows={3} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />;
  }
  if (schema.enum)
    return (
      <Select {...common} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>
        {schema.enum.map((v) => (
          <option key={v} value={v}>{t(`studio.enum.${v}`)}</option>
        ))}
      </Select>
    );
  if (schema.type === "boolean") return <input {...common} type="checkbox" className="size-4 self-start" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />;
  if (schema.type === "integer")
    return <Input {...common} type="number" min={1} dir="ltr" value={typeof value === "number" ? value : ""} onChange={(e) => onChange(e.target.value === "" ? undefined : Number(e.target.value))} />;
  return <Input {...common} dir="auto" value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />;
}
