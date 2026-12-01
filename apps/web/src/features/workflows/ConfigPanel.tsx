import { useTranslation } from "react-i18next";
import { Field, Input } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import type { Issue, NodeRecord } from "./api";
import { FieldInput } from "./FieldInput";
import { configErrors, type Definition, NODE_TYPES } from "./model";

interface Props {
  definition: Definition;
  nodeId: string;
  onChange(next: Definition, group?: string): void;
  onBlur(): void;
  issues: Issue[];
  record?: NodeRecord;
  workflowId: string;
  disabled: boolean;
}

/** Generated from the node type's JSON Schema: there is no hand-written form per node. */
export function ConfigPanel({ definition, nodeId, onChange, onBlur, issues, record, workflowId, disabled }: Props) {
  const { t } = useTranslation();
  const node = definition.nodes.find((n) => n.id === nodeId);
  if (!node) return null;
  const spec = NODE_TYPES[node.type];
  const invalid = configErrors(node.type, node.config);
  const update = (patch: Partial<typeof node>, group: string): void =>
    onChange({ ...definition, nodes: definition.nodes.map((n) => (n.id === nodeId ? { ...n, ...patch } : n)) }, `${nodeId}.${group}`);
  const setField = (name: string, value: unknown): void => {
    const config = { ...node.config };
    if (value === undefined || (value === "" && !spec?.config.required.includes(name))) delete config[name];
    else config[name] = value;
    update({ config }, name);
  };
  const server = issues.filter((i) => i.node_id === nodeId);
  return (
    <div className="flex flex-col gap-3" data-testid="config-panel" onBlur={onBlur}>
      <h2 className="font-semibold">{t(`studio.node.${node.type}`)} <Ltr>{node.id}</Ltr></h2>
      <Field label={t("studio.field.label")}>
        {(id) => <Input id={id} dir="auto" maxLength={80} disabled={disabled} value={node.label ?? ""} onChange={(e) => update({ label: e.target.value }, "label")} />}
      </Field>
      {Object.entries(spec?.config.properties ?? {}).map(([name, schema]) => (
        <Field key={`${nodeId}.${name}`} label={`${t(`studio.field.${schema.title}`)}${spec?.config.required.includes(name) ? " *" : ""}`} hint={schema["x-widget"] === "template" ? t("studio.templateHint", { braces: "{{input}}" }) : schema["x-widget"] === "code" ? t("studio.codeHint") : undefined}>
          {(id) => <FieldInput id={id} schema={schema} value={node.config[name]} onChange={(v) => setField(name, v)} workflowId={workflowId} disabled={disabled} />}
        </Field>
      ))}
      {invalid.length + server.length > 0 ? (
        <ul role="alert" className="flex flex-col gap-1 rounded-nx-md border border-nx-danger bg-nx-danger-bg p-2 text-xs text-nx-danger" data-testid="node-problems">
          {[...new Set([...server.map((i) => i.message), ...(server.length ? [] : invalid)])].map((m) => (
            <li key={m} dir="auto">{m}</li>
          ))}
        </ul>
      ) : null}
      {record?.output_preview !== undefined ? (
        <section>
          <h3 className="text-sm font-semibold">{t("studio.lastOutput")}</h3>
          <pre dir="auto" className="max-h-40 overflow-auto whitespace-pre-wrap rounded-nx-md bg-nx-surface-2 p-2 font-mono text-xs">{record.output_preview}</pre>
        </section>
      ) : null}
      {record?.error ? <p className="text-sm text-nx-danger"><Ltr>{record.error.code}</Ltr> — {record.error.message}</p> : null}
    </div>
  );
}
