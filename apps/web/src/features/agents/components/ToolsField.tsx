import { useTranslation } from "react-i18next";
import { Badge } from "@/components/ui/Badge";
import { Field, Textarea } from "@/components/ui/Field";
import { Ltr } from "@/components/ui/Ltr";
import { useTools } from "../../backend/api/queries";
import type { AgentSpec } from "../../backend/api/schemas";

type Props = { spec: AgentSpec; onChange(next: AgentSpec): void };

/** Tools that reach nothing until their list is filled in: the setting's name and its texts. */
const LISTS: Record<string, { key: string; label: string; hint: string; testId: string }> = {
  http_get: { key: "allowed_hosts", label: "agents.allowedHosts", hint: "agents.allowedHostsHint", testId: "allowed-hosts" },
  browser_read: { key: "allowed_domains", label: "agents.allowedDomains", hint: "agents.allowedDomainsHint", testId: "allowed-domains" },
};

const listOf = (spec: AgentSpec, tool: string, key: string): string[] => {
  const v = spec.tool_config[tool]?.[key];
  return Array.isArray(v) ? v.map(String) : [];
};

/** Which tools the agent may use, which of them need approval, and the allow-lists of those that reach out. */
export function ToolsField({ spec, onChange }: Props) {
  const { t } = useTranslation();
  const tools = useTools();
  const toggle = (name: string, on: boolean): void => {
    const tools = on ? [...spec.tools, name] : spec.tools.filter((x) => x !== name);
    onChange({ ...spec, tools, approval_tools: spec.approval_tools.filter((x) => tools.includes(x)) });
  };
  const needs = (name: string, on: boolean): void =>
    onChange({ ...spec, approval_tools: on ? [...spec.approval_tools, name] : spec.approval_tools.filter((x) => x !== name) });

  return (
    <fieldset className="flex flex-col gap-3">
      <legend className="mb-1 text-sm font-medium">{t("agents.toolsLegend")}</legend>
      {(tools.data ?? []).map((tool) => {
        const on = spec.tools.includes(tool.name);
        return (
          <div key={tool.name} className="rounded-nx-md border border-nx-border p-3">
            <div className="flex flex-wrap items-center gap-3">
              <label className="flex flex-1 items-center gap-2 text-sm font-medium">
                <input type="checkbox" checked={on} onChange={(e) => toggle(tool.name, e.target.checked)} data-testid={`tool-${tool.name}`} />
                <Ltr>{tool.name}</Ltr>
              </label>
              {tool.requires_approval ? <Badge tone="warning">{t("agents.alwaysApproval")}</Badge> : null}
              <Badge tone={tool.risk === "low" ? "neutral" : "warning"}>{t(`agents.risk.${tool.risk}`, { defaultValue: tool.risk })}</Badge>
            </div>
            <p className="mt-1 text-xs text-nx-muted">{tool.description}</p>
            {on && !tool.requires_approval ? (
              <label className="mt-2 flex items-center gap-2 text-xs">
                <input type="checkbox" checked={spec.approval_tools.includes(tool.name)} onChange={(e) => needs(tool.name, e.target.checked)} />
                {t("agents.askBeforeUse")}
              </label>
            ) : null}
            {on && LISTS[tool.name] ? <AllowList spec={spec} tool={tool.name} onChange={onChange} /> : null}
          </div>
        );
      })}
    </fieldset>
  );
}

function AllowList({ spec, tool, onChange }: Props & { tool: string }) {
  const { t } = useTranslation();
  const list = LISTS[tool]!;
  const set = (value: string) =>
    onChange({ ...spec, tool_config: { ...spec.tool_config, [tool]: { [list.key]: value.split(/[\s,]+/).filter(Boolean) } } });
  return (
    <div className="mt-3">
      <Field label={t(list.label)} hint={t(list.hint)}>
        {(id, hint) => (
          <Textarea
            id={id}
            dir="ltr"
            rows={2}
            aria-describedby={hint}
            className="font-mono text-xs"
            value={listOf(spec, tool, list.key).join("\n")}
            onChange={(e) => set(e.target.value)}
            data-testid={list.testId}
          />
        )}
      </Field>
    </div>
  );
}
