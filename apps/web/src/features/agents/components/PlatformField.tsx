import { useTranslation } from "react-i18next";
import { z } from "zod";
import { Field, Input, Textarea } from "@/components/ui/Field";
import { BaseSchema, usePlatform } from "../../backend/api/platformQueries";
import type { AgentSpec } from "../../backend/api/schemas";

type Props = { spec: AgentSpec; onChange(next: AgentSpec): void };

/** Knowledge bases granted to the agent, and its middleware (guardrails and summarization). */
export function PlatformField({ spec, onChange }: Props) {
  const { t } = useTranslation();
  const bases = usePlatform("/knowledge-bases", z.object({ knowledge_bases: z.array(BaseSchema) })).data?.knowledge_bases ?? [];
  const raw = spec.tool_config.knowledge_search?.knowledge_bases;
  const granted = Array.isArray(raw) ? raw.map(String) : [];
  const grant = (id: string, on: boolean): void =>
    onChange({ ...spec, tool_config: { ...spec.tool_config, knowledge_search: { knowledge_bases: on ? [...granted, id] : granted.filter((x) => x !== id) } } });
  return (
    <div className="flex flex-col gap-4">
      <fieldset>
        <legend className="mb-1 text-sm font-medium">{t("agents.knowledge")}</legend>
        <p className="mb-2 text-xs text-nx-muted">{bases.length ? t("agents.knowledgeHint") : t("agents.noKnowledge")}</p>
        {bases.map((b) => (
          <label key={b.id} className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={granted.includes(b.id)} onChange={(e) => grant(b.id, e.target.checked)} />
            <bdi>{b.name}</bdi>
          </label>
        ))}
      </fieldset>
      <Field label={t("agents.blockedTerms")} hint={t("agents.blockedTermsHint")}>
        {(id) => <Textarea id={id} rows={2} dir="auto" value={spec.middleware.blocked_terms.join("\n")} onChange={(e) => onChange({ ...spec, middleware: { ...spec.middleware, blocked_terms: e.target.value ? e.target.value.split("\n") : [] } })} data-testid="blocked-terms" />}
      </Field>
      <Field label={t("agents.summarize")} hint={t("agents.summarizeHint")}>
        {(id) => <Input id={id} type="number" min={500} max={200000} value={spec.middleware.summarize_after_chars ?? ""} onChange={(e) => onChange({ ...spec, middleware: { ...spec.middleware, summarize_after_chars: e.target.value ? Number(e.target.value) : null } })} />}
      </Field>
    </div>
  );
}
